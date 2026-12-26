// Package disk serves host filesystem and Git operations as the execution user.
// The caller authenticates each request and cancels its context on revocation.
package disk

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"time"
	"unicode/utf8"

	"ade/server/internal/api"
	"golang.org/x/sys/unix"
)

type Terminals interface {
	CreateChecked(context.Context, map[string]any, func() error) (map[string]any, error)
	Receipt(context.Context, string) (map[string]any, error)
}

type Agents interface {
	AuthorizeReview(map[string]any) error
}

type service struct {
	git       string
	slots     chan struct{}
	terminals Terminals
	agents    Agents
}

type object = map[string]any
type httpError int

func (e httpError) Error() string { return http.StatusText(int(e)) }

func status(err error) int {
	var code httpError
	switch {
	case errors.As(err, &code):
		return int(code)
	case errors.Is(err, context.Canceled):
		return 401
	case errors.Is(err, context.DeadlineExceeded):
		return 503
	case errors.Is(err, unix.ENOENT), errors.Is(err, unix.ENOTDIR):
		return 404
	case errors.Is(err, unix.EEXIST):
		return 409
	case errors.Is(err, unix.ESTALE):
		return 412
	case errors.Is(err, unix.EXDEV):
		return 422
	case errors.Is(err, unix.ENOSPC), errors.Is(err, unix.EDQUOT):
		return 507
	case errors.Is(err, unix.ENOSYS), errors.Is(err, unix.EINVAL):
		return 503
	default:
		return 403
	}
}

func readBody(r *http.Request, limit int64) ([]byte, error) {
	data, err := io.ReadAll(io.LimitReader(r.Body, limit+1))
	if err != nil {
		return nil, httpError(400)
	}
	if int64(len(data)) > limit {
		return nil, httpError(413)
	}
	return data, r.Context().Err()
}

func readJSON(r *http.Request, limit int64, dest any) error {
	data, err := readBody(r, limit)
	if err != nil {
		return err
	}
	if !utf8.Valid(data) || json.Unmarshal(data, dest) != nil {
		return httpError(400)
	}
	return nil
}

type handler func(http.ResponseWriter, *http.Request) (object, error)

func (s *service) serve(fn handler) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodHead {
			api.Error(w, 405, "Method Not Allowed")
			return
		}
		select {
		case s.slots <- struct{}{}:
			defer func() { <-s.slots }()
		default:
			api.Error(w, 429, "Too Many Requests")
			return
		}
		if r.Context().Err() != nil {
			return
		}
		data, err := fn(w, r)
		if r.Context().Err() != nil {
			return
		}
		if err != nil {
			code := status(err)
			api.Error(w, code, http.StatusText(code))
		} else if data != nil {
			api.JSON(w, 200, data)
		}
	}
}

func Register(mux *http.ServeMux, gitBin string, t Terminals, a Agents) {
	if gitBin == "" {
		gitBin = "git"
	}
	s := &service{gitBin, make(chan struct{}, 4), t, a}
	for _, action := range []string{"tree", "preview", "download", "save", "rename", "delete"} {
		method := "GET"
		if action == "save" || action == "rename" || action == "delete" {
			method = "POST"
		}
		mux.HandleFunc(method+" /v1/files/"+action, s.serve(func(w http.ResponseWriter, r *http.Request) (object, error) {
			timeout := 15 * time.Second
			if action == "delete" {
				timeout = 120 * time.Second
			}
			if action == "download" {
				return fileRequest(w, r, action)
			}
			ctx, cancel := context.WithTimeout(r.Context(), timeout)
			defer cancel()
			return fileRequest(w, r.WithContext(ctx), action)
		}))
	}
	mux.HandleFunc("GET /v1/files/write", s.serve(upload))
	for _, pattern := range []string{"GET /v1/files/git-files", "GET /v1/files/git-status", "GET /v1/files/git-diff", "POST /v1/files/git-diff", "GET /v1/files/commits/git-status", "GET /v1/files/commits/git-diff"} {
		mux.HandleFunc(pattern, s.serve(s.gitRequest))
	}
	mux.HandleFunc("GET /v1/files/task-repo", s.serve(s.repoInfo))
	mux.HandleFunc("POST /v1/worktree", s.serve(s.worktree))
	mux.HandleFunc("POST /v1/review-checks", s.review)
}
