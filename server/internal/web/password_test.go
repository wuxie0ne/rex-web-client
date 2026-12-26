package web

import (
	"bytes"
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestPasswordLifecycle(t *testing.T) {
	const first = "  this is a long passphrase  "
	const second = "第二个密码 containing more than fifteen characters"
	const endpoint = localTestOrigin + "/api/password"
	f := testAuth(t)
	cookie := f.signIn(t, localTestOrigin, f.code())
	change := func(secret, current string, status int) {
		t.Helper()
		body, err := json.Marshal(map[string]string{"password": secret, "current": current})
		if err != nil {
			t.Fatal(err)
		}
		f.call(t, "POST", endpoint, localTestOrigin, cookie, string(body), status)
	}
	f.call(t, "POST", endpoint, localTestOrigin, "", "{}", 401)
	f.call(t, "POST", endpoint, remoteTestOrigin, cookie, "{}", 403)
	f.call(t, "GET", endpoint, "", "", "", 401)
	for _, invalid := range []string{strings.Repeat("界", 14), strings.Repeat("界", 129), first + "\n"} {
		change(invalid, "", 400)
	}
	if f.password.configured() {
		t.Fatal("invalid password persisted")
	}
	change(first, "", 204)
	data, err := os.ReadFile(f.password.path)
	if err != nil || bytes.Contains(data, []byte(first)) {
		t.Fatal("missing verifier or plaintext password")
	}
	w := f.call(t, "GET", endpoint, "", cookie, "", 200)
	if strings.TrimSpace(w.Body.String()) != `{"configured":true}` {
		t.Fatal("wrong password status")
	}

	f.password.mu.Lock()
	func() {
		defer f.password.mu.Unlock()
		f.call(t, "POST", localTestOrigin+"/api/login", localTestOrigin, "", first, 429)
		f.signIn(t, localTestOrigin, f.code())
	}()
	f.call(t, "POST", localTestOrigin+"/api/login", localTestOrigin, "", strings.TrimSpace(first), 403)
	change(second, "", 403)
	change(second, first, 204)
	f.call(t, "POST", localTestOrigin+"/api/login", localTestOrigin, "", first, 403)

	// Restart with the same verifier. Browser cookies and codes are process-local.
	pending := f.code()
	fresh := testAuth(t)
	fresh.password.path = f.password.path
	fresh.call(t, "GET", localTestOrigin+"/api/auth", "", cookie, "", 401)
	fresh.call(t, "POST", localTestOrigin+"/api/login", localTestOrigin, "", pending, 403)
	f.signIn(t, localTestOrigin, pending)
	fresh.signIn(t, localTestOrigin, second)
}

func TestPasswordCommitFailure(t *testing.T) {
	f := testAuth(t)
	cookie := f.signIn(t, localTestOrigin, f.code())
	other := f.signIn(t, localTestOrigin, f.code())
	// A directory in place of the verifier makes atomic replacement fail
	// even in environments that bypass file mode checks.
	if err := os.Mkdir(f.password.path, 0700); err != nil {
		t.Fatal(err)
	}
	body := `{"password":"a replacement fixture","current":"` + f.code() + `"}`
	f.call(t, "POST", localTestOrigin+"/api/password", localTestOrigin, cookie, body, 500)
	f.call(t, "GET", localTestOrigin+"/api/auth", "", other, "", 204)
	f.password.path = filepath.Join(t.TempDir(), "password.json")
	f.mux.HandleFunc("POST /api/revoked", func(w http.ResponseWriter, r *http.Request) {
		f.call(t, "POST", localTestOrigin+"/api/logout", localTestOrigin, cookie, "", 204)
		f.passwordSettings(w, r)
	})
	f.call(t, "POST", localTestOrigin+"/api/revoked", localTestOrigin, cookie, body, 401)
	if f.password.configured() {
		t.Fatal("revoked login committed new password")
	}
}
