package web

import (
	"bytes"
	"cmp"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"maps"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"

	"ade/server/internal/host"
)

type HostConfig struct {
	Label     string `json:"label,omitempty"`
	Socket    string `json:"socket,omitempty"`
	URL       string `json:"url,omitempty"`
	TokenFile string `json:"token_file,omitempty"`
	order     int
}
type HostConfigs map[string]HostConfig

// Preserve sidebar order from the configuration and registry. Hosts without
// an explicit color also use that order when choosing their default.
func orderedHosts(raw []byte, add func(string, json.RawMessage) error) error {
	d := json.NewDecoder(bytes.NewReader(raw))
	first, err := d.Token()
	if err != nil || first != json.Delim('{') {
		return errors.New("invalid host registry")
	}
	seen := map[string]bool{}
	for d.More() {
		key, err := d.Token()
		id, ok := key.(string)
		if err != nil || !ok || seen[id] {
			return errors.New("invalid or duplicate host id")
		}
		seen[id] = true
		var row json.RawMessage
		if err := d.Decode(&row); err != nil {
			return err
		}
		if err := add(id, row); err != nil {
			return err
		}
	}
	if _, err = d.Token(); err != nil || d.Decode(new(any)) != io.EOF {
		return errors.New("invalid host registry")
	}
	return nil
}

func (c *HostConfigs) UnmarshalJSON(raw []byte) error {
	*c = HostConfigs{}
	return orderedHosts(raw, func(id string, data json.RawMessage) error {
		var row HostConfig
		fields := map[string]*string{"label": &row.Label, "url": &row.URL, "socket": &row.Socket, "token_file": &row.TokenFile}
		err := orderedHosts(data, func(key string, raw json.RawMessage) error {
			dest := fields[key]
			if dest == nil {
				return errors.New("unknown ADE host field")
			}
			delete(fields, key)
			return json.Unmarshal(raw, dest)
		})
		if err != nil {
			return err
		}
		if (fields["socket"] == nil) == (fields["url"] == nil) {
			return errors.New("select one ADE socket or HTTPS origin")
		}
		row.order = len(*c)
		(*c)[id] = row
		return nil
	})
}

type machineRow struct {
	id      string
	Label   string `json:"label"`
	Runtime string `json:"runtime"`
	Enabled bool   `json:"enabled"`
	Color   string `json:"color"`
	Icon    string `json:"icon"`
	Address string `json:"address,omitempty"`
	KeyID   string `json:"key_id,omitempty"`
}
type Registry struct {
	mu        sync.RWMutex
	dir       string
	targets   pairTargets
	rows      []machineRow
	inactive  map[string]json.RawMessage
	revision  string
	endpoints map[string]*Endpoint
	probes    chan struct{}
	closed    bool
}

var (
	machineID     = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9_-]{0,39}$`)
	pairingKeyID  = regexp.MustCompile(`^[a-f0-9]{24}$`)
	machineColors = []string{"slate", "violet", "teal", "blue", "orange", "rose", "green", "cyan", "pink", "indigo", "amber", "emerald", "red", "sky", "purple", "olive", "brown", "graphite"}
	machineIcons  = []string{"host", "remote", "terminal", "cloud", "cube", "code", "bolt", "chip"}
)

func nextColor(rows []machineRow) string {
	used := map[string]int{}
	for _, row := range rows {
		used[row.Color]++
	}
	return slices.MinFunc(machineColors, func(a, b string) int { return cmp.Compare(used[a], used[b]) })
}
func machineLabel(label string) string {
	for _, r := range label {
		if !unicode.IsPrint(r) {
			return ""
		}
	}
	label = strings.TrimSpace(label)
	if utf8.RuneCountInString(label) > 40 {
		return ""
	}
	return label
}
func registryID(n int) string {
	b := make([]byte, n)
	rand.Read(b)
	return hex.EncodeToString(b)
}

func NewRegistry(dir string, hosts map[string]HostConfig, targets []string) (*Registry, error) {
	rules, err := parseTargets(targets)
	if err != nil {
		return nil, err
	}
	reg := &Registry{dir: dir, targets: rules, revision: registryID(8), endpoints: map[string]*Endpoint{}, inactive: map[string]json.RawMessage{}, probes: make(chan struct{}, 3)}
	if len(hosts) == 0 {
		hosts = HostConfigs{"studio": {Label: "Studio", Socket: filepath.Join(filepath.Dir(dir), "host", "host.sock")}}
	}
	var saved []string
	raw, err := os.ReadFile(filepath.Join(dir, "machines.json"))
	if err == nil {
		if err = orderedHosts(raw, func(id string, data json.RawMessage) error {
			saved = append(saved, id)
			reg.inactive[id] = data
			return nil
		}); err != nil {
			return nil, err
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	ids := slices.Sorted(maps.Keys(hosts))
	slices.SortStableFunc(ids, func(a, b string) int { return cmp.Compare(hosts[a].order, hosts[b].order) })
	for _, id := range saved {
		if _, fixed := hosts[id]; !fixed {
			ids = append(ids, id)
		}
	}
	for _, id := range ids {
		cfg, fixed := hosts[id]
		var row machineRow
		if data, ok := reg.inactive[id]; ok {
			var fields map[string]json.RawMessage
			if json.Unmarshal(data, &fields) != nil || fields == nil {
				return nil, errors.New("invalid machine row")
			}
			if fixed && (fields["address"] != nil || fields["url"] != nil) {
				return nil, errors.New("conflicting ADE host id")
			}
			// Retired records can have a different schema. Keep them opaque.
			if !fixed && (fields["address"] == nil || json.Unmarshal(fields["runtime"], &row.Runtime) != nil || row.Runtime != "ade") {
				continue
			}
			if err := json.Unmarshal(data, &row); err != nil {
				return nil, err
			}
			if !fixed && fields["key_id"] != nil && row.KeyID == "" {
				return nil, errors.New("empty ADE pairing key reference")
			}
		}
		if !machineID.MatchString(id) {
			return nil, errors.New("invalid ADE host id")
		}
		row.id = id
		if fixed {
			row.Label = cmp.Or(row.Label, cfg.Label, id)
			row.Enabled = true
			row.Runtime = "ade"
			row.KeyID = ""
			socket := host.Path(cfg.Socket)
			origin := "http://localhost"
			if socket != "" {
				if cfg.URL != "" || !filepath.IsAbs(socket) {
					return nil, errors.New("expected one absolute ADE socket path")
				}
			} else {
				if cfg.TokenFile == "" {
					return nil, errors.New("HTTPS host requires a token file")
				}
				origin, err = hostOrigin(cfg.URL)
				if err != nil {
					return nil, err
				}
			}
			reg.endpoints[id] = newEndpoint(origin, socket, host.Path(cfg.TokenFile), reg.identityPath(id))
		} else {
			row.Address, err = hostOrigin(strings.TrimSuffix(strings.TrimSpace(row.Address), "/"))
			if err != nil || row.KeyID != "" && !pairingKeyID.MatchString(row.KeyID) {
				return nil, errors.New("invalid paired host")
			}
			if row.Enabled {
				reg.endpoints[id] = reg.pairedEndpoint(row)
			}
		}
		if row.Label = machineLabel(row.Label); row.Label == "" {
			return nil, errors.New("invalid ADE host label")
		}
		if !slices.Contains(machineIcons, row.Icon) {
			row.Icon = "remote"
		}
		if !slices.Contains(machineColors, row.Color) {
			row.Color = ""
		}
		reg.rows = append(reg.rows, row)
		delete(reg.inactive, id)
	}
	for i, row := range reg.rows {
		if row.Color == "" {
			reg.rows[i].Color = nextColor(reg.rows)
		}
	}
	return reg, nil
}

func (m *Registry) identityPath(id string) string {
	return filepath.Join(m.dir, "identities", id+".id")
}
func (m *Registry) pairedEndpoint(row machineRow) *Endpoint {
	path := filepath.Join(m.dir, "paired", cmp.Or(row.KeyID, row.id)+".key")
	return newEndpoint(row.Address, "", path, m.identityPath(row.id))
}

func (m *Registry) Endpoint(id string) *Endpoint {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.endpoints[id]
}
func (m *Registry) Snapshot() map[string]*Endpoint {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return maps.Clone(m.endpoints)
}
func (m *Registry) Label(id string) string {
	m.mu.RLock()
	defer m.mu.RUnlock()
	for _, row := range m.rows {
		if row.id == id {
			return row.Label
		}
	}
	return ""
}
func (m *Registry) Close() {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.closed = true
	for _, ep := range m.endpoints {
		ep.Close()
	}
	clear(m.endpoints)
}

func (m *Registry) View() object {
	m.mu.RLock()
	defer m.mu.RUnlock()
	rows := make([]object, 0, len(m.rows))
	for _, r := range m.rows {
		row := object{"id": r.id, "label": r.Label, "runtime": "ade", "enabled": r.Enabled, "icon": r.Icon, "color": r.Color, "fixed": r.Address == "", "files": true, "transport": "ade", "available": m.endpoints[r.id] != nil}
		if r.Address != "" {
			row["address"] = r.Address
		}
		rows = append(rows, row)
	}
	return object{"revision": m.revision, "adePairing": m.targets == nil || len(m.targets) > 0, "nextColor": nextColor(m.rows), "hosts": rows}
}

// Registry rows and revision become visible only after the atomic replacement.
func (m *Registry) save(rows []machineRow) error {
	inactive, err := json.Marshal(m.inactive)
	if err != nil {
		return err
	}
	doc := bytes.NewBuffer(inactive[:len(inactive)-1])
	for _, row := range rows {
		if doc.Len() > 1 {
			doc.WriteByte(',')
		}
		key, _ := json.Marshal(row.id)
		doc.Write(key)
		doc.WriteByte(':')
		value, err := json.Marshal(row)
		if err != nil {
			return err
		}
		doc.Write(value)
	}
	doc.WriteByte('}')
	if err := writeState(filepath.Join(m.dir, "machines.json"), json.RawMessage(doc.Bytes())); err != nil {
		return err
	}
	m.rows = rows
	m.revision = registryID(8)
	return nil
}

type machineError struct {
	status int
	code   string
}

func (e *machineError) Error() string { return e.code }

var (
	configChanged = &machineError{409, "portico.config_changed"}
	probeBusy     = &machineError{429, "portico.probe_busy"}
	badMachine    = &machineError{400, ""}
	noMachine     = &machineError{404, ""}
	noLogin       = &machineError{401, ""}
)

func (m *Registry) Check(ctx context.Context, id string) (object, error) {
	ep := m.Endpoint(id)
	if ep == nil {
		return nil, noMachine
	}
	start := time.Now()
	_, _, info, err := ep.connection(ctx, true)
	if err != nil {
		return nil, err
	}
	data, err := ep.Request(ctx, "terminals", nil, nil)
	if err != nil {
		return nil, err
	}
	elapsed := time.Since(start).Round(time.Millisecond).Milliseconds()
	terms, ok := data["terminals"].([]any)
	if !ok || str(data["version"]) == "" {
		return nil, errHostResponse
	}
	var metrics any
	if slices.Contains(info.Capabilities, "diagnostics") {
		metrics, err = ep.Request(ctx, "diagnostics", nil, nil)
		if err != nil {
			return nil, err
		}
	}
	if m.Endpoint(id) != ep {
		return nil, &machineError{410, ""}
	}
	return object{"metrics": metrics, "version": data["version"], "revision": info.Protocol, "server_version": info.Version, "arch": info.Arch, "count": len(terms), "rpcMs": elapsed}, nil
}

func (m *Registry) update(data object, valid func() bool) (*Endpoint, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if !valid() {
		return nil, noLogin
	}
	if m.closed || data["revision"] != m.revision {
		return nil, configChanged
	}
	id := str(data["id"])
	index := slices.IndexFunc(m.rows, func(r machineRow) bool { return r.id == id })
	if index < 0 {
		return nil, noMachine
	}
	rows := slices.Clone(m.rows)
	row := &rows[index]
	action := str(data["action"])
	var forget *Endpoint
	switch action {
	case "rename":
		name := machineLabel(str(data["label"]))
		if name == "" {
			return nil, &machineError{400, "portico.invalid_host_name"}
		}
		for _, r := range rows {
			if id != r.id && strings.EqualFold(r.Label, name) {
				return nil, &machineError{409, "portico.host_name_taken"}
			}
		}
		row.Label = name
	case "appearance":
		if c, ok := data["color"]; ok {
			row.Color = str(c)
		}
		if i, ok := data["icon"]; ok {
			row.Icon = str(i)
		}
		if !slices.Contains(machineColors, row.Color) || !slices.Contains(machineIcons, row.Icon) {
			return nil, &machineError{400, "portico.invalid_appearance"}
		}
	default:
		if row.Address == "" {
			return nil, &machineError{403, "portico.local_host_unsupported"}
		}
		switch action {
		case "remove":
			forget = m.pairedEndpoint(*row)
			rows = slices.Delete(rows, index, index+1)
		case "enable", "disable":
			row.Enabled = action == "enable"
		default:
			return nil, badMachine
		}
	}
	if err := m.save(rows); err != nil {
		return nil, err
	}
	if action == "remove" || action == "disable" {
		if ep := m.endpoints[id]; ep != nil {
			ep.Close()
			delete(m.endpoints, id)
		}
	} else if action == "enable" && m.endpoints[id] == nil {
		m.endpoints[id] = m.pairedEndpoint(*row)
	}
	return forget, nil
}

func (m *Registry) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Method == "GET" {
		writeJSON(w, 200, m.View())
		return
	}
	if r.Method != "POST" {
		w.WriteHeader(405)
		return
	}
	var data object
	if err := readJSON(r, 2048, &data); err != nil || data == nil {
		var tooLarge *http.MaxBytesError
		if errors.As(err, &tooLarge) {
			w.WriteHeader(413)
		} else {
			w.WriteHeader(400)
		}
		return
	}
	valid := func() bool { return authorized(r) }
	if !valid() {
		w.WriteHeader(401)
		return
	}
	var result object
	var err error
	switch data["action"] {
	case "check":
		select {
		case m.probes <- struct{}{}:
			defer func() { <-m.probes }()
		default:
			err = probeBusy
		}
		if err != nil {
			break
		}
		result, err = m.Check(r.Context(), str(data["id"]))
		if errors.Is(err, ErrCredentials) {
			w.Header().Set("X-ADE-Error", "credentials")
			err = &machineError{502, "portico.host_credentials"}
		} else if errors.Is(err, ErrIncompatible) {
			err = &machineError{502, "portico.host_incompatible"}
		} else if err != nil {
			var known *machineError
			if !errors.As(err, &known) {
				err = &machineError{502, "portico.host_unreachable"}
			}
		}
	case "pair":
		result, err = m.pair(r.Context(), data, valid)
	default:
		var forget *Endpoint
		forget, err = m.update(data, valid)
		if err == nil {
			result = m.View()
			if forget != nil {
				result["revoked"] = revoke(forget)
				os.Remove(forget.TokenFile)
				os.Remove(forget.identity)
			}
		}
	}
	if !valid() {
		w.WriteHeader(401)
		return
	}
	if err != nil {
		var failure *machineError
		if !errors.As(err, &failure) {
			failure = &machineError{500, "portico.config_save_failed"}
		}
		relayError(w, failure.status, failure.code)
		return
	}
	writeJSON(w, 200, result)
}
