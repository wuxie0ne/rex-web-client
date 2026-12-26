package web

import (
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode"
	"unicode/utf8"

	"golang.org/x/crypto/scrypt"
)

type webPassword struct {
	path     string
	mu       sync.Mutex
	failures []time.Time
}

type passwordRecord struct {
	Version int    `json:"version"`
	Salt    string `json:"salt"`
	Scrypt  string `json:"scrypt"`
}

func validPassword(value string) bool {
	n := utf8.RuneCountInString(value)
	return n >= 15 && n <= 128 && strings.TrimSpace(value) != "" &&
		strings.IndexFunc(value, func(r rune) bool { return !unicode.IsPrint(r) }) < 0
}

func derivePassword(secret string, salt []byte) ([]byte, error) {
	// Version 1 uses the exact UTF-8 bytes, including any surrounding spaces.
	return scrypt.Key([]byte(secret), salt, 1<<17, 8, 1, 32)
}

func (p *webPassword) acquire(w http.ResponseWriter) bool {
	// Each scrypt invocation uses 128 MiB. Do not queue expensive work or
	// block independent logins that have a single-use code.
	if p.mu.TryLock() {
		return true
	}
	w.Header().Set("Retry-After", "1")
	w.WriteHeader(http.StatusTooManyRequests)
	return false
}

func (p *webPassword) configured() bool {
	_, err := os.Stat(p.path)
	return !errors.Is(err, os.ErrNotExist)
}

func (p *webPassword) read() ([]byte, []byte, error) {
	f, err := os.Open(p.path)
	if err != nil {
		return nil, nil, err
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, 1025))
	var record passwordRecord
	if err != nil || len(b) > 1024 || json.Unmarshal(b, &record) != nil || record.Version != 1 {
		return nil, nil, errors.New("invalid password record")
	}
	salt, err1 := hex.DecodeString(record.Salt)
	digest, err2 := hex.DecodeString(record.Scrypt)
	if err1 != nil || err2 != nil || len(salt) != 16 || len(digest) != 32 {
		return nil, nil, errors.New("invalid password verifier")
	}
	return salt, digest, nil
}

func (p *webPassword) verify(w http.ResponseWriter, secret string) bool {
	now := time.Now()
	for len(p.failures) > 0 && now.Sub(p.failures[0]) >= time.Minute {
		p.failures = p.failures[1:]
	}
	if len(p.failures) >= 5 {
		retry := 1 + int((time.Minute-now.Sub(p.failures[0]))/time.Second)
		w.Header().Set("Retry-After", strconv.Itoa(retry))
		w.WriteHeader(http.StatusTooManyRequests)
		return false
	}
	salt, expected, err := p.read()
	if errors.Is(err, os.ErrNotExist) {
		w.WriteHeader(http.StatusForbidden)
		return false
	}
	if err != nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		return false
	}
	if validPassword(secret) {
		digest, err := derivePassword(secret, salt)
		if err != nil {
			w.WriteHeader(http.StatusServiceUnavailable)
			return false
		}
		if subtle.ConstantTimeCompare(digest, expected) == 1 {
			p.failures = nil
			return true
		}
	}
	p.failures = append(p.failures, time.Now())
	w.WriteHeader(http.StatusForbidden)
	return false
}

func (a *auth) passwordSettings(w http.ResponseWriter, r *http.Request) {
	p := &a.password
	if r.Method != http.MethodPost {
		writeJSON(w, 200, map[string]bool{"configured": p.configured()})
		return
	}
	var body map[string]any
	if readJSON(r, 2048, &body) != nil {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	secret, _ := body["password"].(string)
	current, ok := body["current"].(string)
	if _, set := body["current"]; !validPassword(secret) || set && !ok {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	if !p.acquire(w) {
		return
	}
	defer p.mu.Unlock()
	if p.configured() {
		a.mu.Lock()
		code := a.consumeLocked(current)
		a.mu.Unlock()
		if !code && !p.verify(w, current) {
			return
		}
	}
	salt := make([]byte, 16)
	rand.Read(salt)
	digest, err := derivePassword(secret, salt)
	if err != nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		return
	}
	record := passwordRecord{1, hex.EncodeToString(salt), hex.EncodeToString(digest)}
	// A logout may have won the race with scrypt. Save and revoke together
	// so no login authorized by the previous verifier survives the write.
	a.mu.Lock()
	defer a.mu.Unlock()
	l := requestLogin(r)
	if !l.activeLocked() || r.Context().Err() != nil {
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	if writeState(p.path, record) != nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	p.failures = nil
	clear(a.codes)
	for _, other := range a.sessions {
		if other != l {
			other.removeLocked()
		}
	}
	w.WriteHeader(http.StatusNoContent)
}
