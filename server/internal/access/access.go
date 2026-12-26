// Package access binds authorization to the accepting listener, never Host headers.
package access

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"

	"ade/server/internal/api"
	"ade/server/internal/state"
)

const alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"

var tokenPattern = regexp.MustCompile("^[a-zA-Z0-9_-]{43}$")
var labelPattern = regexp.MustCompile("^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
var suffixPattern = regexp.MustCompile("^[a-z]+$")

func Origin(value string) (string, error) {
	u, err := url.Parse(strings.TrimSuffix(strings.TrimSpace(value), "/"))
	invalid := errors.New("expected a private HTTPS origin")
	if err != nil || u.Scheme != "https" || u.User != nil || u.Path != "" || u.RawQuery != "" || u.Fragment != "" || u.ForceQuery || len(u.Hostname()) > 253 || strings.HasSuffix(u.Host, ":") {
		return "", invalid
	}
	labels := strings.Split(u.Hostname(), ".")
	if len(labels) < 2 || !suffixPattern.MatchString(labels[len(labels)-1]) {
		return "", invalid
	}
	for _, l := range labels {
		if !labelPattern.MatchString(l) {
			return "", invalid
		}
	}
	if port := u.Port(); port != "" {
		if n, err := strconv.Atoi(port); err != nil || n > 65535 || port[0] == '0' {
			return "", invalid
		}
	}
	return "https://" + strings.TrimSuffix(u.Host, ":443"), nil
}

type connection struct{}

func WithConn(ctx context.Context, c net.Conn) context.Context {
	return context.WithValue(ctx, connection{}, c)
}

type request struct {
	cancel context.CancelFunc
	conn   net.Conn
}
type Access struct {
	HostID       string
	stopping     bool
	wg           sync.WaitGroup
	mu           sync.Mutex
	path, token  string
	grants       map[string]bool
	requests     map[*request]string
	code, origin string
	deadline     time.Time
	remaining    int
}

func New(dir, token string) (*Access, error) {
	a := &Access{path: filepath.Join(dir, "gateways.json"), token: token, grants: map[string]bool{}, requests: map[*request]string{}}
	data, err := os.ReadFile(a.path)
	if errors.Is(err, os.ErrNotExist) {
		return a, nil
	}
	if err != nil {
		return nil, err
	}
	var hashes []string
	if err = json.Unmarshal(data, &hashes); err != nil {
		return nil, err
	}
	for _, hash := range hashes {
		if _, err := hex.DecodeString(hash); err != nil || len(hash) != 64 {
			return nil, errors.New("invalid gateway registry")
		}
		a.grants[hash] = true
	}
	return a, nil
}
func hash(s string) string   { return fmt.Sprintf("%x", sha256.Sum256([]byte(s))) }
func equal(a, b string) bool { return subtle.ConstantTimeCompare([]byte(a), []byte(b)) == 1 }
func (a *Access) save(grants map[string]bool) error {
	// Retain the Python host's digest list for an offline rollback.
	if err := state.JSON(a.path, slices.Sorted(maps.Keys(grants))); err != nil {
		return err
	}
	a.grants = grants
	return nil
}

func (a *Access) Handler(remote bool, next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if remote && r.URL.Path == "/v1/pair" {
			a.exchange(w, r)
			return
		}
		auth := r.Header.Get("Authorization")
		key := ""
		if remote {
			key = hash(strings.TrimPrefix(auth, "Bearer "))
			if !strings.HasPrefix(auth, "Bearer ") {
				w.WriteHeader(401)
				return
			}
		} else if !equal(auth, a.token) {
			w.WriteHeader(401)
			return
		}
		if id := r.Header.Get("X-ADE-Host"); id != "" && id != a.HostID {
			api.Error(w, 409, "host_changed")
			return
		}
		if r.URL.Path == "/v1/pair/admin" && !remote {
			a.admin(w, r)
			return
		}
		if r.URL.Path == "/v1/unpair" && remote && r.Method == "POST" {
			a.revoke(w, key, "")
			return
		}
		if strings.HasPrefix(r.URL.Path, "/v1/pair") || r.URL.Path == "/v1/unpair" {
			w.WriteHeader(403)
			return
		}
		ctx, cancel := context.WithCancel(r.Context())
		defer cancel()
		c, _ := ctx.Value(connection{}).(net.Conn)
		entry := &request{cancel, c}
		a.mu.Lock()
		if remote && !a.grants[key] {
			a.mu.Unlock()
			w.WriteHeader(401)
			return
		}
		if a.stopping {
			a.mu.Unlock()
			w.WriteHeader(503)
			return
		}
		a.wg.Add(1)
		defer a.wg.Done()
		a.requests[entry] = key
		a.mu.Unlock()
		defer func() { a.mu.Lock(); delete(a.requests, entry); a.mu.Unlock() }()
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}
func (a *Access) Close() {
	defer a.wg.Wait()
	a.mu.Lock()
	a.stopping = true
	defer a.mu.Unlock()
	for req := range a.requests {
		req.cancel()
		if req.conn != nil {
			req.conn.Close()
		}
	}
}
func decode(r *http.Request, v any) bool {
	b, err := io.ReadAll(io.LimitReader(r.Body, 1025))
	return err == nil && len(b) <= 1024 && json.Unmarshal(b, v) == nil
}
func (a *Access) revoke(w http.ResponseWriter, key, id string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if key != "" && !a.grants[key] {
		w.WriteHeader(401)
		return
	}
	updated := maps.Clone(a.grants)
	if key != "" {
		delete(updated, key)
	} else if id == "all" {
		clear(updated)
	} else {
		for k := range updated {
			if k[:16] == id {
				delete(updated, k)
			}
		}
		if len(updated)+1 != len(a.grants) {
			w.WriteHeader(404)
			return
		}
	}
	if err := a.save(updated); err != nil {
		w.WriteHeader(500)
		return
	}
	if id == "all" {
		a.code = ""
	}
	for req, k := range a.requests {
		if k != "" && !updated[k] {
			req.cancel()
			if req.conn != nil {
				req.conn.Close()
			}
		}
	}
	api.JSON(w, 200, map[string]bool{"revoked": true})
}
func (a *Access) admin(w http.ResponseWriter, r *http.Request) {
	if r.Method != "POST" {
		w.WriteHeader(405)
		return
	}
	var input struct {
		Origin string
		Revoke bool
		Device string
		List   bool
	}
	if !decode(r, &input) {
		w.WriteHeader(400)
		return
	}
	if input.Revoke {
		a.revoke(w, "", "all")
		return
	}
	if input.Device != "" {
		if len(input.Device) != 16 {
			w.WriteHeader(400)
			return
		}
		a.revoke(w, "", input.Device)
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if input.List {
		ids := []string{}
		for _, k := range slices.Sorted(maps.Keys(a.grants)) {
			ids = append(ids, k[:16])
		}
		api.JSON(w, 200, map[string]any{"devices": ids})
		return
	}
	origin, err := Origin(input.Origin)
	if err != nil {
		w.WriteHeader(400)
		return
	}
	if len(a.grants) >= 32 {
		api.Error(w, 409, "gateway_limit")
		return
	}
	b := make([]byte, 16)
	rand.Read(b)
	for i, c := range b {
		b[i] = alphabet[c&31]
	}
	a.code = string(b)
	a.origin = origin
	a.remaining = 5
	a.deadline = time.Now().Add(5 * time.Minute)
	api.JSON(w, 200, map[string]string{"code": fmt.Sprintf("%s-%s-%s-%s", b[:4], b[4:8], b[8:12], b[12:])})
}
func (a *Access) exchange(w http.ResponseWriter, r *http.Request) {
	var input struct{ Origin, Code, Token string }
	if r.Method == "POST" {
		if !decode(r, &input) {
			w.WriteHeader(400)
			return
		}
	} else if r.Method != "GET" {
		w.WriteHeader(405)
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.code == "" || !time.Now().Before(a.deadline) {
		w.WriteHeader(410)
		return
	}
	if r.Method == "GET" {
		api.JSON(w, 200, map[string]string{"service": "ade", "ticket": a.code[:4], "origin": a.origin})
		return
	}
	if input.Origin != a.origin {
		w.WriteHeader(409)
		return
	}
	if !tokenPattern.MatchString(input.Token) {
		w.WriteHeader(400)
		return
	}
	code := strings.ToUpper(strings.NewReplacer("-", "", " ", "").Replace(input.Code))
	if !equal(code, a.code) {
		a.remaining--
		if a.remaining <= 0 {
			a.code = ""
		}
		w.WriteHeader(401)
		return
	}
	a.code = ""
	grants := maps.Clone(a.grants)
	grants[hash(input.Token)] = true
	if err := a.save(grants); err != nil {
		w.WriteHeader(500)
		return
	}
	api.JSON(w, 200, map[string]bool{"paired": true})
}
