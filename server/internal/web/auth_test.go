package web

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/coder/websocket"
	"golang.org/x/sys/unix"
)

const localTestOrigin = "http://127.0.0.1:17835"
const remoteTestOrigin = "https://studio.test:9443"

type authFixture struct {
	*auth
	mux *http.ServeMux
}

func testAuth(t *testing.T) authFixture {
	a := newAuth(t.TempDir(), localTestOrigin, remoteTestOrigin)
	t.Cleanup(a.close)
	mux := http.NewServeMux()
	a.register(mux)
	return authFixture{a, mux}
}

func (f authFixture) call(t *testing.T, method, uri, origin, cookie, body string, status int) *httptest.ResponseRecorder {
	t.Helper()
	r := httptest.NewRequest(method, uri, strings.NewReader(body))
	if cookie != "" {
		r.Header.Set("Cookie", cookie)
	}
	if origin != "" {
		r.Header.Set("Origin", origin)
	}
	w := httptest.NewRecorder()
	f.guard(f.mux).ServeHTTP(w, r)
	if w.Code != status {
		t.Fatalf("%s %s: got %d, want %d", method, r.URL.Path, w.Code, status)
	}
	if w.Header().Get("Content-Security-Policy") != browserPolicy {
		t.Fatal("missing CSP")
	}
	return w
}

func (f authFixture) signIn(t *testing.T, origin, secret string) string {
	t.Helper()
	w := f.call(t, "POST", origin+"/api/login", origin, "", secret, 200)
	cookies := w.Result().Cookies()
	if len(cookies) != 1 {
		t.Fatal("expected one login cookie")
	}
	c := cookies[0]
	if !c.HttpOnly || c.Path != "/" || c.MaxAge != 28800 || c.SameSite != http.SameSiteStrictMode || c.Secure != (origin == remoteTestOrigin) {
		t.Fatal("cookie policy changed")
	}
	if w.Header().Get("Cache-Control") != "no-store" || w.Header().Get("X-Portico-Lock-Minutes") != "60" ||
		w.Header().Get("X-Portico-Login") == "" || w.Header().Get("X-Portico-Idle-Ms") == "" {
		t.Fatal("missing browser lease headers")
	}
	return c.Name + "=" + c.Value
}

func TestAuthSitesAndBroker(t *testing.T) {
	f := testAuth(t)
	broker := filepath.Join(t.TempDir(), "code.sock")
	ln, err := f.listen(broker)
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	if _, err := f.listen(broker); !errors.Is(err, unix.EADDRINUSE) {
		t.Fatal("duplicate broker")
	}
	if _, err := readLoginCode(broker, os.Getpid()+1); err == nil {
		t.Fatal("accepted wrong login broker PID")
	}
	if _, err := readLoginCode(broker, os.Getpid()); err != nil {
		t.Fatal(err)
	}
	code, err := LoginCode(broker)
	if err != nil {
		t.Fatal(err)
	}
	f.call(t, "GET", "http://other.invalid/", "", "", "", 403)
	f.call(t, "POST", localTestOrigin+"/api/login", remoteTestOrigin, "", code, 403)
	f.call(t, "POST", localTestOrigin+"/api/login", "", "", code, 403)
	local := f.signIn(t, localTestOrigin, code+"\n")
	f.call(t, "POST", localTestOrigin+"/api/login", localTestOrigin, "", code, 403)
	remote := f.signIn(t, remoteTestOrigin, f.code())
	if !strings.HasPrefix(local, "portico-17835=") || !strings.HasPrefix(remote, "__Host-portico-9443=") {
		t.Fatal("cookies must follow public ports")
	}
	copied := strings.Replace(local, "portico-17835", "__Host-portico-9443", 1)
	f.call(t, "GET", remoteTestOrigin+"/api/auth", "", copied, "", 401)
	f.call(t, "GET", localTestOrigin+"/api/auth", "", local, "", 204)
	testAuth(t).call(t, "GET", localTestOrigin+"/api/auth", "", local, "", 401)
	for _, path := range []string{"/api/studio/terminal", "/api/studio/files/write", "/api/studio/files/copy", "/api/studio/events", "/api/sync/tasks/events"} {
		f.call(t, "GET", localTestOrigin+path, "", local, "", 403)
		f.call(t, "GET", localTestOrigin+path, remoteTestOrigin, local, "", 403)
		f.call(t, "GET", localTestOrigin+path, localTestOrigin, "", "", 401)
	}
	w := f.call(t, "POST", remoteTestOrigin+"/api/logout", remoteTestOrigin, remote, "", 204)
	if w.Result().Cookies()[0].MaxAge >= 0 {
		t.Fatal("logout did not delete cookie")
	}
	f.call(t, "GET", remoteTestOrigin+"/api/auth", "", remote, "", 401)
	f.call(t, "GET", localTestOrigin+"/api/auth", "", local, "", 204)
}

func TestAuthIdleAndLateResponse(t *testing.T) {
	f := testAuth(t)
	cookie := f.signIn(t, localTestOrigin, f.code())
	other := f.signIn(t, localTestOrigin, f.code())
	w := f.call(t, "GET", localTestOrigin+"/api/auth", "", cookie, "", 204)
	tag := w.Header().Get("X-Portico-Login")
	idle := func(body string, status int) {
		t.Helper()
		f.call(t, "POST", localTestOrigin+"/api/idle", localTestOrigin, cookie, strings.Replace(body, "TAG", tag, 1), status)
	}
	idle(`{"login":"stale","lock":true}`, 409)
	for _, bad := range []string{"null", "-1", "1.5", "true", "481"} {
		idle(`{"login":"TAG","minutes":`+bad+`}`, 400)
	}
	idle(`{"login":"TAG","age":28800001}`, 400)
	idle(`{"login":"TAG","minutes":0}`, 204)
	f.mux.HandleFunc("GET /api/delayed", func(w http.ResponseWriter, r *http.Request) {
		if !authorized(r) {
			t.Fatal("invalid initial login")
		}
		l := requestLogin(r)
		f.mu.Lock()
		absolute := l.deadline.Equal(l.expires)
		l.last = time.Now().Add(-2 * time.Minute)
		f.mu.Unlock()
		if !absolute {
			t.Fatal("idle disabled should keep absolute expiration")
		}
		idle(`{"login":"TAG","age":120000,"minutes":1}`, 204)
		select {
		case <-r.Context().Done():
		case <-time.After(2 * time.Second):
			t.Fatal("deadline did not cancel the active request")
		}
		if authorized(r) {
			t.Fatal("expired login still authorized")
		}
		w.Header().Set("Content-Disposition", "private")
		_, _ = w.Write([]byte("late result"))
	})
	w = f.call(t, "GET", localTestOrigin+"/api/delayed", "", cookie, "", 401)
	if w.Body.Len() != 0 || w.Header().Get("Content-Disposition") != "" {
		t.Fatal("late response leaked after expiry")
	}
	f.call(t, "GET", localTestOrigin+"/api/auth", "", other, "", 204)
	f.call(t, "GET", localTestOrigin+"/api/auth", "", cookie, "", 401)
}

func TestAuthRevokesHijackedStream(t *testing.T) {
	f := testAuth(t)
	var updates revisions
	f.mux.HandleFunc("GET /api/changes/events", updates.events)
	server := httptest.NewServer(f.guard(f.mux))
	defer server.Close()
	cookie := f.signIn(t, localTestOrigin, f.code())
	ctx, cancel := context.WithTimeout(t.Context(), 3*time.Second)
	defer cancel()
	ws, _, err := websocket.Dial(ctx, "ws"+strings.TrimPrefix(server.URL, "http")+"/api/changes/events",
		&websocket.DialOptions{Host: "127.0.0.1:17835", HTTPHeader: http.Header{"Origin": {localTestOrigin}, "Cookie": {cookie}}})
	if err != nil {
		t.Fatal(err)
	}
	defer ws.CloseNow()
	if _, _, err := ws.Read(ctx); err != nil {
		t.Fatal(err)
	}
	f.call(t, "POST", localTestOrigin+"/api/logout", localTestOrigin, cookie, "", 204)
	if _, _, err := ws.Read(ctx); err == nil || ctx.Err() != nil {
		t.Fatal("stream did not close on logout")
	}
}

func TestAuthStoredPasswordAndReset(t *testing.T) {
	f := testAuth(t)
	// Synthetic fixture produced by hashlib.scrypt using the v1 parameters.
	original := "  example fixture 密码  "
	record := passwordRecord{1, "000102030405060708090a0b0c0d0e0f", "9e46c508b837d9f47fe72f24e6872dd7c5639403cea661d706f0ec256bdec286"}
	if err := writeState(f.password.path, record); err != nil {
		t.Fatal(err)
	}
	cookie := f.signIn(t, localTestOrigin, original)
	other := f.signIn(t, localTestOrigin, f.code())
	for _, bad := range []string{`{"password":"short"}`, `{"password":"                   "}`, `{"password":"test string long enough","current":null}`} {
		f.call(t, "POST", localTestOrigin+"/api/password", localTestOrigin, cookie, bad, 400)
	}
	for range 5 {
		f.call(t, "POST", localTestOrigin+"/api/login", localTestOrigin, "", "short", 403)
	}
	w := f.call(t, "POST", localTestOrigin+"/api/login", localTestOrigin, "", original, 429)
	if w.Header().Get("Retry-After") == "" {
		t.Fatal("missing retry delay")
	}
	reset, discard := f.code(), f.code()
	f.call(t, "POST", localTestOrigin+"/api/password", localTestOrigin, cookie, `{"current":"`+reset+`","password":"a replacement fixture"}`, 204)
	f.call(t, "GET", localTestOrigin+"/api/auth", "", other, "", 401)
	f.call(t, "GET", localTestOrigin+"/api/auth", "", cookie, "", 204)
	if _, ok := f.codes[discard]; ok {
		t.Fatal("code survived password change")
	}
	info, err := os.Stat(f.password.path)
	if err != nil || info.Mode().Perm() != 0600 {
		t.Fatal("password file is not private")
	}
	f.signIn(t, localTestOrigin, "a replacement fixture")
}
