package disk

import (
	"context"
	"encoding/hex"
	"errors"
	"math"
	"net/http"
	"path/filepath"
	"regexp"
	"strings"

	"ade/server/internal/api"
)

var runID = regexp.MustCompile("^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
var reportID = regexp.MustCompile("^[a-f0-9]{32}$")
var errStale = errors.New("review_stale")

func validateReview(data object) (scope, bool) {
	review, _ := data["review"].(object)
	q := scope{str(review["source"]), str(review["base"]), str(review["head"]), str(data["cwd"])}
	run := str(data["run"])
	create, ok := review["create"].(bool)
	if !ok || len(review) != 6 || !runID.MatchString(run) || !runID.MatchString(str(data["agent"])) ||
		!oid.MatchString(q.base) || !oid.MatchString(q.head) || q.base == q.head || len(q.base) != len(q.head) {
		return q, false
	}
	if create && q.cwd != q.source+"-check-"+strings.ReplaceAll(run, "-", "")[:12] {
		return q, false
	}
	for _, path := range []string{q.source, q.cwd} {
		if !filepath.IsAbs(path) || !printable(path) || len(path) > 4095 {
			return q, false
		}
	}
	turn, ok := review["turn"].(float64)
	reports, _ := review["reports"].([]any)
	if !ok || turn < 0 || turn != math.Trunc(turn) || turn >= 1<<53 || len(reports) < 1 || len(reports) > 3 {
		return q, false
	}
	seen := map[string]bool{}
	for _, id := range reports {
		key := str(id)
		if !reportID.MatchString(key) || seen[key] {
			return q, false
		}
		seen[key] = true
	}
	switch str(data["action"]) {
	case "run":
		argv, _ := data["argv"].([]any)
		if len(data) != 6 || len(argv) == 0 {
			return q, false
		}
		for _, value := range argv {
			arg, ok := value.(string)
			if !ok || strings.ContainsRune(arg, 0) {
				return q, false
			}
		}
	case "inspect_record", "lookup", "inspect":
		if len(data) != 5 || data["action"] == "inspect" && create {
			return q, false
		}
	default:
		return q, false
	}
	return q, true
}

func reviewFailure(w http.ResponseWriter, err error) {
	var problem interface{ StatusCode() int }
	switch {
	case errors.As(err, &problem):
		api.Error(w, problem.StatusCode(), err.Error())
	case errors.Is(err, context.Canceled):
		api.Error(w, 401, "Unauthorized")
	case err == errStale || err == errTree || err == errRange || err == errMissing || err == errUnavailable ||
		err == errDirty || err == errExists || err == errCreate || err == errUncertain || err == errGit:
		api.Error(w, 409, err.Error())
	default:
		api.Error(w, 503, "unavailable")
	}
}

func (s *service) review(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	var data object
	if err := readJSON(r, 128<<10, &data); err != nil {
		api.Error(w, status(err), err.Error())
		return
	}
	q, ok := validateReview(data)
	if !ok {
		api.Error(w, 400, "Bad Request")
		return
	}
	run := str(data["run"])
	review := data["review"].(object)
	if data["action"] == "inspect_record" {
		row := s.inspectRecord(ctx, q)
		if ctx.Err() != nil {
			return
		}
		row["run"] = run
		api.JSON(w, 200, row)
		return
	}
	// Keep the original receipt namespace across host upgrades. Looking up a
	// lost receipt never needs the command itself or a live agent.
	key := "review-check-" + hex.EncodeToString(api.Digest(object{
		"run": run, "agent": data["agent"], "cwd": q.cwd, "review": review,
	}))
	respond := func(row object, err error) {
		if ctx.Err() != nil {
			return
		}
		if err != nil {
			reviewFailure(w, err)
			return
		}
		api.JSON(w, 200, object{"run": run, "terminal": row})
	}
	if data["action"] == "lookup" {
		respond(s.terminals.Receipt(ctx, key))
		return
	}
	authorize := func() error {
		if err := ctx.Err(); err != nil {
			return err
		}
		if err := s.agents.AuthorizeReview(data); err != nil {
			if err.Error() == "review_missing" {
				return errMissing
			}
			return errStale
		}
		return nil
	}
	err := authorize()
	if err == nil {
		if review["create"] == true {
			err = s.prepareCheckout(ctx, q, authorize)
		} else {
			err = s.checkCheckout(ctx, q)
		}
	}
	if err == nil {
		err = authorize()
	}
	if err != nil {
		reviewFailure(w, err)
		return
	}
	if data["action"] == "inspect" {
		api.JSON(w, 200, object{"run": run, "cwd": q.cwd, "head": q.head})
		return
	}
	launch := object{"key": key, "cwd": q.cwd, "argv": data["argv"], "label": "check-" + run[:8]}
	respond(s.terminals.CreateChecked(ctx, launch, authorize))
}
