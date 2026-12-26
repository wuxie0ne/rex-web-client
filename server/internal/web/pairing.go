package web

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

var (
	invitationSyntax  = regexp.MustCompile(`^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{16}$`)
	invalidInvitation = &machineError{400, "portico.invalid_pair_request"}
	invalidTicket     = &machineError{400, "portico.invalid_pair_code"}
	peersUnavailable  = &machineError{424, "portico.peers_unavailable"}
	targetExists      = &machineError{409, "portico.target_exists"}
)

func exchange(ctx context.Context, client *http.Client, origin string, payload object) (object, error) {
	method := "GET"
	var body io.Reader
	if payload != nil {
		method = "POST"
		data, err := json.Marshal(payload)
		if err != nil {
			return nil, err
		}
		body = bytes.NewReader(data)
	}
	req, err := http.NewRequestWithContext(ctx, method, origin+"/v1/pair", body)
	if err != nil {
		return nil, err
	}
	if payload != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode == 401 || resp.StatusCode == 410 {
		return nil, invalidTicket
	}
	var data object
	if resp.StatusCode != 200 || hostJSON(resp, 2048, &data) != nil || data == nil {
		return nil, errHostResponse
	}
	return data, nil
}

func stageToken(path string) (string, error) {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return "", err
	}
	token := loginToken(32)
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_EXCL, 0600)
	if err != nil {
		return "", err
	}
	_, err = f.WriteString(token)
	if err == nil {
		err = f.Sync()
	}
	if e := f.Close(); err == nil {
		err = e
	}
	if err != nil {
		os.Remove(path)
		return "", err
	}
	return token, nil
}

func revoke(ep *Endpoint) bool {
	defer ep.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	data, err := ep.Request(ctx, "unpair", object{}, nil)
	return err == nil && data["revoked"] == true
}

// The just-issued token belongs to this attempt alone. Roll it back even
// after a broken info handshake or after the browser has disconnected.
func undoPair(origin, token string) {
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	pool := newHostPool(ctx, "", nil)
	req, err := http.NewRequestWithContext(ctx, "POST", origin+"/v1/unpair", strings.NewReader("{}"))
	if err != nil {
		return
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Content-Type", "application/json")
	resp, err := pool.client.Do(req)
	if err == nil {
		resp.Body.Close()
	}
}

func checkPairStream(ctx context.Context, ep *Endpoint) error {
	ws, err := ep.Stream(ctx, "terminals/events", false)
	if err != nil {
		return err
	}
	defer ws.CloseNow()
	_, data, err := ws.Read(ctx)
	if err != nil {
		return err
	}
	var snapshot struct {
		Version   string            `json:"version"`
		Terminals []json.RawMessage `json:"terminals"`
	}
	if json.Unmarshal(data, &snapshot) != nil || snapshot.Version == "" || snapshot.Terminals == nil {
		return errHostResponse
	}
	return nil
}

func (m *Registry) preparePair(data object, address string) (machineRow, *Endpoint, error) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	if m.closed || data["revision"] != m.revision {
		return machineRow{}, nil, configChanged
	}
	row := machineRow{id: "A" + registryID(6), Runtime: "ade", Address: address, Label: machineLabel(str(data["label"])), Enabled: true, Color: nextColor(m.rows), Icon: "remote"}
	if row.Label == "" {
		return row, nil, &machineError{400, "portico.invalid_host_name"}
	}
	var old *Endpoint
	if data["id"] != nil {
		id := str(data["id"])
		index := slices.IndexFunc(m.rows, func(r machineRow) bool { return r.id == id && r.Address != "" })
		if index < 0 {
			return row, nil, noMachine
		}
		if info, err := os.Stat(m.identityPath(id)); err != nil || !info.Mode().IsRegular() {
			return row, nil, &machineError{409, "portico.verify_host_first"}
		}
		before := m.rows[index]
		row.id = id
		row.KeyID = registryID(12)
		row.Enabled, row.Color, row.Icon = before.Enabled, before.Color, before.Icon
		old = m.pairedEndpoint(before)
	} else if len(m.rows) >= 17 {
		return row, nil, &machineError{400, "portico.host_limit"}
	}
	for _, r := range m.rows {
		if r.id == row.id && old != nil {
			continue
		}
		if r.Address == address || m.endpoints[r.id] != nil && m.endpoints[r.id].Origin == address {
			return row, nil, targetExists
		}
		if strings.EqualFold(r.Label, row.Label) {
			return row, nil, &machineError{409, "portico.host_name_taken"}
		}
	}
	return row, old, nil
}

func (m *Registry) commitPair(row machineRow, ep *Endpoint, revision string, valid func() bool) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if !valid() {
		return noLogin
	}
	if m.closed || revision != m.revision {
		return &machineError{409, "portico.pair_config_changed"}
	}
	rows := slices.Clone(m.rows)
	if row.KeyID != "" {
		for i, r := range rows {
			if r.id == row.id {
				rows[i] = row
			}
		}
	} else {
		for _, r := range rows {
			raw, err := os.ReadFile(m.identityPath(r.id))
			if err == nil && strings.TrimSpace(string(raw)) == ep.pinned {
				return targetExists
			}
			if err != nil && !errors.Is(err, os.ErrNotExist) {
				return err
			}
		}
		rows = append(rows, row)
	}
	if err := m.save(rows); err != nil {
		return err
	}
	if prev := m.endpoints[row.id]; prev != nil {
		prev.Close()
		delete(m.endpoints, row.id)
	}
	if row.Enabled {
		m.endpoints[row.id] = ep
	} else {
		ep.Close()
	}
	return nil
}

func (m *Registry) pair(ctx context.Context, data object, valid func() bool) (object, error) {
	if m.targets != nil && len(m.targets) == 0 {
		return nil, &machineError{403, "portico.pairing_disabled"}
	}
	for k := range data {
		switch k {
		case "action", "revision", "url", "code", "label", "id":
		default:
			return nil, badMachine
		}
	}
	m.mu.RLock()
	revision := m.revision
	m.mu.RUnlock()
	if data["revision"] != revision {
		return nil, configChanged
	}
	code := strings.NewReplacer("-", "", " ", "").Replace(strings.ToUpper(strings.TrimSpace(str(data["code"]))))
	if !invitationSyntax.MatchString(code) {
		return nil, invalidInvitation
	}
	address, err := resolveTarget(ctx, str(data["url"]), m.targets)
	if errors.Is(err, errPeers) {
		return nil, peersUnavailable
	}
	if err != nil {
		return nil, invalidInvitation
	}
	row, old, err := m.preparePair(data, address)
	if err != nil {
		return nil, err
	}
	if old != nil {
		defer old.Close()
	}
	select {
	case m.probes <- struct{}{}:
		defer func() { <-m.probes }()
	default:
		return nil, probeBusy
	}
	if m.targets == nil {
		allowed, err := isTailPeer(ctx, address)
		if err != nil {
			return nil, peersUnavailable
		}
		if !allowed {
			return nil, &machineError{403, "portico.pair_port_denied"}
		}
	} else if !m.targets.accepts(address) {
		return nil, &machineError{403, "portico.pair_target_denied"}
	}

	return m.registerPair(ctx, row, old, code, revision, valid)
}

// All network operations run outside the registry lock. Verify the original
// login and revision again when publishing the new credential.
func (m *Registry) registerPair(ctx context.Context, row machineRow, old *Endpoint, code, revision string, valid func() bool) (object, error) {
	address := row.Address
	ctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	pool := newHostPool(ctx, "", nil)
	ticket, err := exchange(ctx, pool.client, address, nil)
	if err == invalidTicket {
		return nil, err
	}
	if err != nil {
		var dns *net.DNSError
		if errors.As(err, &dns) {
			return nil, &machineError{424, "portico.dns_failed"}
		}
		return nil, &machineError{424, "portico.host_unverified"}
	}
	if len(ticket) != 3 || ticket["service"] != "ade" || ticket["ticket"] != code[:4] || ticket["origin"] != address {
		return nil, &machineError{400, "portico.pair_target_mismatch"}
	}
	if !valid() {
		return nil, noLogin
	}
	ep := m.pairedEndpoint(row)
	token, err := stageToken(ep.TokenFile)
	if err != nil {
		ep.Close()
		return nil, err
	}
	committed := false
	defer func() {
		if !committed {
			ep.Close()
			undoPair(address, token)
			os.Remove(ep.TokenFile)
			if old == nil && ep.pinned != "" {
				os.Remove(ep.identity)
			}
		}
	}()
	reply, err := exchange(ctx, pool.client, address, object{"origin": address, "code": code, "token": token})
	if err == invalidTicket {
		return nil, err
	}
	if err == nil && len(reply) == 1 && reply["paired"] == true {
		err = checkPairStream(ctx, ep)
	} else {
		err = errHostResponse
	}
	if errors.Is(err, ErrIncompatible) {
		return nil, &machineError{424, "portico.host_incompatible"}
	}
	if err != nil {
		return nil, &machineError{424, "portico.pair_incomplete"}
	}
	if err = m.commitPair(row, ep, revision, valid); err != nil {
		return nil, err
	}
	committed = true
	result := m.View()
	if old != nil {
		// Never send a saved token to an old address that may have been reassigned.
		old.Origin = address
		result["revoked"] = revoke(old)
		os.Remove(old.TokenFile)
	}
	return result, nil
}
