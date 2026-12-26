package web

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

const loginLifetime = 8 * time.Hour
const browserPolicy = "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'"

type browserSite struct {
	origin, cookie string
	secure         bool
}

type auth struct {
	sites    map[string]browserSite
	password webPassword
	mu       sync.Mutex
	closed   bool
	codes    map[string]time.Time
	sessions map[string]*browserLogin
}

type browserLogin struct {
	owner                   *auth
	key, tag, host          string
	minutes                 int
	last, expires, deadline time.Time
	timer                   *time.Timer
	ctx                     context.Context
	revoke                  context.CancelFunc
}

type loginKey struct{}

func newAuth(stateDir, loopbackOrigin, httpsOrigin string) *auth {
	a := &auth{
		sites:    make(map[string]browserSite),
		codes:    make(map[string]time.Time),
		sessions: make(map[string]*browserLogin),
	}
	a.password.path = filepath.Join(stateDir, "password.json")
	for _, origin := range []string{loopbackOrigin, httpsOrigin} {
		if origin == "" {
			continue
		}
		// Configuration supplies canonical origins, never forwarded headers.
		u, err := url.Parse(origin)
		if err != nil || u.Host == "" {
			continue
		}
		site := browserSite{origin, "portico", u.Scheme == "https"}
		if site.secure {
			site.cookie = "__Host-portico"
		}
		// Browser cookies span ports, so use the public port of this site.
		if u.Port() != "" {
			site.cookie += "-" + u.Port()
		}
		a.sites[u.Host] = site
	}
	return a
}

func (a *auth) register(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/login", a.login)
	mux.HandleFunc("GET /api/auth", func(w http.ResponseWriter, r *http.Request) {
		loginHeaders(w, r)
		w.WriteHeader(http.StatusNoContent)
	})
	mux.HandleFunc("POST /api/logout", a.logout)
	mux.HandleFunc("POST /api/idle", a.idle)
	mux.HandleFunc("GET /api/password", a.passwordSettings)
	mux.HandleFunc("POST /api/password", a.passwordSettings)
}

func (a *auth) close() {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.closed = true
	clear(a.codes)
	for _, l := range a.sessions {
		l.removeLocked()
	}
}

func (a *auth) consumeLocked(code string) bool {
	code = strings.TrimSpace(code)
	expiry := a.codes[code]
	delete(a.codes, code)
	return time.Now().Before(expiry)
}

func (l *browserLogin) removeLocked() {
	delete(l.owner.sessions, l.key)
	l.timer.Stop()
	l.revoke()
}

func (l *browserLogin) activeLocked() bool {
	return l != nil && l.owner.sessions[l.key] == l && time.Now().Before(l.deadline)
}

func (l *browserLogin) updateLocked(minutes int, age time.Duration) {
	l.minutes = minutes
	if event := time.Now().Add(-age); event.After(l.last) {
		l.last = event
	}
	l.deadline = l.expires
	if minutes > 0 {
		if d := l.last.Add(time.Duration(minutes) * time.Minute); d.Before(l.deadline) {
			l.deadline = d
		}
	}
	if l.timer != nil {
		l.timer.Stop()
	}
	l.timer = time.AfterFunc(time.Until(l.deadline), func() {
		a := l.owner
		a.mu.Lock()
		defer a.mu.Unlock()
		// A previous timer may already be waiting for the mutex when an
		// activity report extends the deadline. Recheck the current lease.
		if a.sessions[l.key] == l && !time.Now().Before(l.deadline) {
			l.removeLocked()
		}
	})
}

func (l *browserLogin) headersLocked(h http.Header) {
	h.Set("X-Portico-Login", l.tag)
	h.Set("X-Portico-Idle-Ms", strconv.FormatInt(time.Since(l.last).Milliseconds(), 10))
	h.Set("X-Portico-Lock-Minutes", strconv.Itoa(l.minutes))
}

func requestLogin(r *http.Request) *browserLogin {
	l, _ := r.Context().Value(loginKey{}).(*browserLogin)
	return l
}

func loginHeaders(w http.ResponseWriter, r *http.Request) {
	l := requestLogin(r)
	l.owner.mu.Lock()
	defer l.owner.mu.Unlock()
	l.headersLocked(w.Header())
}

func authorized(r *http.Request) bool {
	l := requestLogin(r)
	if l == nil || r.Context().Err() != nil {
		return false
	}
	l.owner.mu.Lock()
	defer l.owner.mu.Unlock()
	return l.activeLocked()
}

// Recheck slow reads just before committing headers. Stream owners use the
// request context to stop after headers have been sent or the socket hijacked.
type browserRead struct {
	http.ResponseWriter
	login             *browserLogin
	committed, denied bool
}

func (b *browserRead) Unwrap() http.ResponseWriter { return b.ResponseWriter }
func (b *browserRead) WriteHeader(status int) {
	if b.committed {
		return
	}
	b.committed = true
	b.login.owner.mu.Lock()
	b.denied = !b.login.activeLocked()
	b.login.owner.mu.Unlock()
	if b.denied {
		clear(b.Header())
		b.Header().Set("Cache-Control", "no-store")
		b.Header().Set("Content-Security-Policy", browserPolicy)
		status = http.StatusUnauthorized
	}
	b.ResponseWriter.WriteHeader(status)
}

func (b *browserRead) Write(p []byte) (int, error) {
	if !b.committed {
		b.WriteHeader(http.StatusOK)
	}
	if b.denied {
		return 0, context.Canceled
	}
	return b.ResponseWriter.Write(p)
}

func (a *auth) guard(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Security-Policy", browserPolicy)
		site, ok := a.sites[r.Host]
		if !ok {
			w.WriteHeader(http.StatusForbidden)
			return
		}
		path := r.URL.Path
		if !strings.HasPrefix(path, "/api/") {
			next.ServeHTTP(w, r)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		stream := r.Header.Get("Upgrade") != "" || strings.HasSuffix(path, "/terminal") ||
			strings.HasSuffix(path, "/write") || strings.HasSuffix(path, "/copy") || strings.HasSuffix(path, "/events")
		if r.Method != http.MethodGet || stream {
			if origins := r.Header.Values("Origin"); len(origins) != 1 || origins[0] != site.origin {
				w.WriteHeader(http.StatusForbidden)
				return
			}
		}
		if path == "/api/login" {
			next.ServeHTTP(w, r)
			return
		}
		cookie, err := r.Cookie(site.cookie)
		if err != nil {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		a.mu.Lock()
		l := a.sessions[cookie.Value]
		valid := l.activeLocked() && l.host == r.Host
		a.mu.Unlock()
		if !valid {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		ctx, cancel := context.WithCancel(context.WithValue(r.Context(), loginKey{}, l))
		defer cancel()
		stop := context.AfterFunc(l.ctx, cancel)
		defer stop()
		if r.Method == http.MethodGet || r.Method == http.MethodHead {
			w = &browserRead{ResponseWriter: w, login: l}
		}
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}

func (s browserSite) setCookie(w http.ResponseWriter, key string) {
	age := int(loginLifetime.Seconds())
	if key == "" {
		age = -1
	}
	http.SetCookie(w, &http.Cookie{Name: s.cookie, Value: key, Path: "/", Secure: s.secure,
		HttpOnly: true, SameSite: http.SameSiteStrictMode, MaxAge: age})
}

func (a *auth) login(w http.ResponseWriter, r *http.Request) {
	minutes := 60
	if value := r.Header.Get("X-Portico-Lock-Minutes"); value != "" {
		n, err := strconv.Atoi(value)
		if err != nil || n < 0 || n > 480 {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		minutes = n
	}
	b, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 2048))
	if err != nil || !utf8.Valid(b) {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	secret := string(b)
	a.mu.Lock()
	if !a.consumeLocked(secret) {
		a.mu.Unlock()
		if !a.password.acquire(w) {
			return
		}
		defer a.password.mu.Unlock()
		if !a.password.verify(w, secret) {
			return
		}
		a.mu.Lock()
	}
	if a.closed || r.Context().Err() != nil {
		a.mu.Unlock()
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	key := loginToken(32)
	var marker [12]byte
	rand.Read(marker[:])
	ctx, revoke := context.WithCancel(context.Background())
	l := &browserLogin{owner: a, key: key, host: r.Host, tag: hex.EncodeToString(marker[:]),
		expires: time.Now().Add(loginLifetime), ctx: ctx, revoke: revoke}
	a.sessions[key] = l
	l.updateLocked(minutes, 0)
	l.headersLocked(w.Header())
	a.mu.Unlock()
	a.sites[r.Host].setCookie(w, key)
	writeJSON(w, 200, true)
}

func (a *auth) logout(w http.ResponseWriter, r *http.Request) {
	a.mu.Lock()
	requestLogin(r).removeLocked()
	a.mu.Unlock()
	a.sites[r.Host].setCookie(w, "")
	w.WriteHeader(http.StatusNoContent)
}

func (a *auth) idle(w http.ResponseWriter, r *http.Request) {
	var data map[string]json.RawMessage
	if readJSON(r, 2048, &data) != nil {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	l := requestLogin(r)
	if !l.activeLocked() {
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	var tag string
	if json.Unmarshal(data["login"], &tag) != nil || tag != l.tag {
		w.WriteHeader(http.StatusConflict)
		return
	}
	if string(data["lock"]) == "true" {
		l.removeLocked()
	} else {
		minutes, age := l.minutes, 0
		for key, value := range map[string]*int{"minutes": &minutes, "age": &age} {
			if raw, ok := data[key]; ok && (string(raw) == "null" || json.Unmarshal(raw, value) != nil) {
				w.WriteHeader(http.StatusBadRequest)
				return
			}
		}
		if minutes < 0 || minutes > 480 || age < 0 || age > 28800000 {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		l.updateLocked(minutes, time.Duration(age)*time.Millisecond)
	}
	w.WriteHeader(http.StatusNoContent)
}
