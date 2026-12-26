package web

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"syscall"
	"time"

	"ade/server/internal/host"
	"github.com/coder/websocket"
	"github.com/google/uuid"
)

var (
	ErrCredentials  = errors.New("ADE credentials rejected")
	ErrIncompatible = errors.New("incompatible ADE host")
	errHostResponse = errors.New("invalid ADE response")
	tokenSyntax     = regexp.MustCompile(`^[A-Za-z0-9_-]{32,256}$`)
)

type HostError struct {
	Status int
	Code   string
}

func (e *HostError) Error() string { return "ADE host request failed" }

// Endpoint pointers are registration leases. Disabling or replacing a host
// ends its lease even if the next registration uses the same address.
type Endpoint struct {
	Origin, Socket, TokenFile string
	identity                  string
	lifetime                  context.Context
	cancel                    context.CancelFunc
	gate                      chan struct{}
	pool                      *hostPool
	pinned                    string
}

func newEndpoint(origin, socket, tokenFile, identity string) *Endpoint {
	life, cancel := context.WithCancel(context.Background())
	return &Endpoint{Origin: origin, Socket: socket, TokenFile: tokenFile, identity: identity, lifetime: life, cancel: cancel, gate: make(chan struct{}, 1)}
}
func (e *Endpoint) Done() <-chan struct{} { return e.lifetime.Done() }
func (e *Endpoint) Close()                { e.cancel() }

type hostPool struct {
	client *http.Client
	cancel context.CancelFunc
	socket os.FileInfo
	info   host.Info
}

// CloseIdleConnections alone cannot retire upgraded WebSockets or stop an
// active download. Tie each connection to its registration and socket inode.
type leasedConn struct {
	net.Conn
	stop func() bool
}

func (c *leasedConn) Close() error { c.stop(); return c.Conn.Close() }

func newHostPool(parent context.Context, socket string, stat os.FileInfo) *hostPool {
	generation, cancel := context.WithCancel(parent)
	transport := &http.Transport{
		MaxIdleConnsPerHost: 16, IdleConnTimeout: 90 * time.Second,
		TLSHandshakeTimeout: 5 * time.Second,
		DialContext: func(ctx context.Context, network, address string) (net.Conn, error) {
			ctx, stop := context.WithTimeout(ctx, 5*time.Second)
			defer stop()
			if generation.Err() != nil {
				return nil, net.ErrClosed
			}
			var c net.Conn
			var err error
			if socket != "" {
				var d net.Dialer
				c, err = d.DialContext(ctx, "unix", socket)
			} else {
				c, err = dialPeer(ctx, network, address)
			}
			if err != nil {
				return nil, err
			}
			return &leasedConn{c, context.AfterFunc(generation, func() { c.Close() })}, nil
		},
	}
	client := &http.Client{Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	return &hostPool{client: client, cancel: cancel, socket: stat}
}

func (e *Endpoint) headers() (http.Header, error) {
	h := http.Header{}
	if e.Socket != "" {
		h.Set("Accept-Encoding", "identity")
	}
	// Never cache bearer tokens with the connection pool.
	if e.TokenFile != "" {
		if err := host.Private(e.TokenFile, false); err != nil {
			return nil, err
		}
		raw, err := os.ReadFile(e.TokenFile)
		if err != nil {
			return nil, err
		}
		token := strings.TrimSpace(string(raw))
		if !tokenSyntax.MatchString(token) {
			return nil, errors.New("invalid ADE token file")
		}
		h.Set("Authorization", "Bearer "+token)
	}
	return h, nil
}

func pinIdentity(path, id string) error {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return err
	}
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		// A concurrent doctor may win. Publish one complete file without ever
		// replacing an existing identity, then check the winner.
		f, err := os.CreateTemp(filepath.Dir(path), ".identity-")
		if err != nil {
			return err
		}
		defer os.Remove(f.Name())
		_, err = f.WriteString(id)
		closeErr := f.Close()
		if err != nil {
			return err
		}
		if closeErr != nil {
			return closeErr
		}
		if err = os.Link(f.Name(), path); err != nil && !errors.Is(err, os.ErrExist) {
			return err
		}
		data, err = os.ReadFile(path)
		if err != nil {
			return err
		}
	} else if err != nil {
		return err
	}
	if strings.TrimSpace(string(data)) != id {
		return ErrIncompatible
	}
	return nil
}

func hostJSON(resp *http.Response, limit int64, dst any) error {
	ct, _, _ := mime.ParseMediaType(resp.Header.Get("Content-Type"))
	if ct != "application/json" {
		return errHostResponse
	}
	input := &io.LimitedReader{R: resp.Body, N: limit + 1}
	d := json.NewDecoder(input)
	d.UseNumber()
	if d.Decode(dst) != nil || d.Decode(new(any)) != io.EOF || input.N == 0 {
		return errHostResponse
	}
	return nil
}

func (e *Endpoint) verify(ctx context.Context, h http.Header) (host.Info, error) {
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "GET", e.Origin+"/v1/info", nil)
	if err != nil {
		return host.Info{}, err
	}
	req.Header = h.Clone()
	resp, err := e.pool.client.Do(req)
	if err != nil {
		return host.Info{}, err
	}
	defer resp.Body.Close()
	if resp.StatusCode == 401 {
		return host.Info{}, ErrCredentials
	}
	var info host.Info
	if resp.StatusCode != 200 || hostJSON(resp, 16384, &info) != nil || info.Protocol != host.Protocol || info.Version == "" || info.Arch == "" || uuid.Validate(info.Instance) != nil {
		return host.Info{}, ErrIncompatible
	}
	for _, required := range []string{"local_input", "snapshot", "files", "git", "acp", "review_checks"} {
		if !slices.Contains(info.Capabilities, required) {
			return host.Info{}, ErrIncompatible
		}
	}
	id, err := uuid.Parse(info.HostID)
	if err != nil {
		return host.Info{}, ErrIncompatible
	}
	info.HostID = id.String()
	if e.pinned != "" && info.HostID != e.pinned {
		return host.Info{}, ErrIncompatible
	}
	if e.identity != "" {
		if err := pinIdentity(e.identity, info.HostID); err != nil {
			return host.Info{}, err
		}
	}
	e.pinned = info.HostID
	return info, nil
}

func (e *Endpoint) connection(ctx context.Context, refresh bool) (*http.Client, http.Header, host.Info, error) {
	// A pending info check must not prevent other callers from cancelling.
	select {
	case e.gate <- struct{}{}:
		defer func() { <-e.gate }()
	case <-ctx.Done():
		return nil, nil, host.Info{}, ctx.Err()
	case <-e.Done():
		return nil, nil, host.Info{}, net.ErrClosed
	}
	if e.lifetime.Err() != nil {
		return nil, nil, host.Info{}, net.ErrClosed
	}
	if ctx.Err() != nil {
		return nil, nil, host.Info{}, ctx.Err()
	}
	var stat os.FileInfo
	if e.Socket != "" {
		var err error
		stat, err = os.Stat(e.Socket)
		if err != nil {
			return nil, nil, host.Info{}, err
		}
		if p := e.pool; p != nil && (!os.SameFile(p.socket, stat) || p.socket.Sys().(*syscall.Stat_t).Ctim != stat.Sys().(*syscall.Stat_t).Ctim) {
			p.cancel()
			e.pool = nil
		}
	}
	if e.pool == nil {
		e.pool = newHostPool(e.lifetime, e.Socket, stat)
	}
	h, err := e.headers()
	if err != nil {
		return nil, nil, host.Info{}, err
	}
	if refresh || e.pool.info.HostID == "" {
		// Failure invalidates the cache. A later request must handshake again.
		e.pool.info, err = e.verify(ctx, h)
		if err != nil {
			return nil, nil, host.Info{}, err
		}
	}
	h.Set("X-ADE-Host", e.pinned)
	return e.pool.client, h, e.pool.info, nil
}

func (e *Endpoint) Do(ctx context.Context, method, path string, query url.Values, body io.Reader, header http.Header) (*http.Response, error) {
	client, h, _, err := e.connection(ctx, false)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, method, e.Origin+"/v1/"+path, body)
	if err != nil {
		return nil, err
	}
	if len(query) > 0 {
		req.URL.RawQuery = query.Encode()
	}
	for _, k := range []string{"Content-Type", "Accept-Encoding"} {
		if value := header.Get(k); value != "" {
			h.Set(k, value)
		}
	}
	req.Header = h
	return client.Do(req)
}

func (e *Endpoint) Request(ctx context.Context, path string, body any, query url.Values) (map[string]any, error) {
	timeout := 30 * time.Second
	switch path {
	case "review-checks":
		timeout = 100 * time.Second
	case "worktree":
		timeout = 70 * time.Second
	}
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	var payload io.Reader
	method := "GET"
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		method = "POST"
		payload = bytes.NewReader(data)
	}
	resp, err := e.Do(ctx, method, path, query, payload, http.Header{"Content-Type": {"application/json"}})
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode == 401 {
		return nil, ErrCredentials
	}
	var data map[string]any
	if hostJSON(resp, 32<<20, &data) != nil || data == nil {
		return nil, errHostResponse
	}
	if resp.StatusCode != 200 {
		code, _ := data["error"].(string)
		return nil, &HostError{Status: resp.StatusCode, Code: code}
	}
	return data, nil
}

func (e *Endpoint) Stream(ctx context.Context, path string, compress bool) (*websocket.Conn, error) {
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	client, h, _, err := e.connection(ctx, path == "terminals/events")
	if err != nil {
		return nil, err
	}
	opts := &websocket.DialOptions{HTTPClient: client, HTTPHeader: h}
	if compress && e.Socket == "" {
		opts.CompressionMode = websocket.CompressionContextTakeover
	}
	conn, resp, err := websocket.Dial(ctx, e.Origin+"/v1/"+path, opts)
	if err != nil {
		if resp == nil {
			return nil, err
		}
		if resp.StatusCode == 401 {
			return nil, ErrCredentials
		}
		return nil, &HostError{Status: resp.StatusCode}
	}
	conn.SetReadLimit(17 << 20)
	return conn, nil
}
