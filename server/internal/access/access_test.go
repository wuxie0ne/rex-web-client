package access

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"
)

func send(h http.Handler, path, body, token string) *httptest.ResponseRecorder {
	method := "POST"
	if body == "" {
		method = "GET"
	}
	req := httptest.NewRequest(method, path, strings.NewReader(body))
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	req.Header.Set("Host", "localhost")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, req)
	return w
}
func TestGrant(t *testing.T) {
	dir := t.TempDir()
	a, err := New(dir, "")
	if err != nil {
		t.Fatal(err)
	}
	next := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(200) })
	local, remote := a.Handler(false, next), a.Handler(true, next)
	token := strings.Repeat("x", 43)
	pair := func() string {
		w := send(local, "/v1/pair/admin", `{"origin":"https://build.example.com:443"}`, "")
		var d struct{ Code string }
		if json.Unmarshal(w.Body.Bytes(), &d) != nil || len(d.Code) != 19 {
			t.Fatal(w.Code)
		}
		return `{"origin":"https://build.example.com","token":"` + token + `","code":"` + d.Code + `"}`
	}
	if send(remote, "/v1/info", "", "").Code != 401 {
		t.Fatal("anonymous")
	}
	body := pair()
	for range 5 {
		if send(remote, "/v1/pair", strings.Replace(body, "code\":\"", "code\":\"X", 1), "").Code != 401 {
			t.Fatal("attempt budget")
		}
	}
	if send(remote, "/v1/pair", body, "").Code != 410 {
		t.Fatal("exhausted")
	}
	body = pair()
	var wg sync.WaitGroup
	statuses := make(chan int, 2)
	for range 2 {
		wg.Go(func() { statuses <- send(remote, "/v1/pair", body, "").Code })
	}
	wg.Wait()
	if <-statuses+<-statuses != 610 {
		t.Fatal("replayed")
	}
	a, err = New(dir, "")
	if err != nil {
		t.Fatal(err)
	}
	local, remote = a.Handler(false, next), a.Handler(true, next)
	if send(remote, "/v1/pair/admin", "{}", token).Code != 403 || send(remote, "/v1/info", "", token).Code != 200 {
		t.Fatal("listener boundaries")
	}
	entered, done := make(chan struct{}), make(chan struct{})
	go send(a.Handler(true, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { close(entered); <-r.Context().Done(); close(done) })), "/v1/events", "", token)
	<-entered
	if send(local, "/v1/pair/admin", `{"device":"`+hash(token)[:16]+`"}`, "").Code != 200 {
		t.Fatal("revoke")
	}
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("still active")
	}
	if send(remote, "/v1/info", "", token).Code != 401 {
		t.Fatal("revoked")
	}
}
func TestOrigin(t *testing.T) {
	for _, s := range []string{"http://host.example", "https://host.example:0", "https://host.example:65536", "https://admin@host.example", "https://host.example/path", "https://bad", "https://host.example?x=1"} {
		if _, err := Origin(s); err == nil {
			t.Error(s)
		}
	}
}
