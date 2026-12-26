package agent

import (
	"bytes"
	"encoding/json"
	"net/http/httptest"
	"strconv"
	"sync"
	"testing"
)

func TestSummaryFollowsConversationRevision(t *testing.T) {
	s := &Service{changed: make(chan struct{}), order: []string{"lead", "peer"}}
	peer := &conversation{s: s, id: "peer"}
	a := &conversation{s: s, id: "lead", outgoing: map[string]*delegation{"peer": {manual: true}}}
	s.agents = map[string]*conversation{"lead": a, "peer": peer}
	a.history.add("report_issue", "private", object{"status": "unread", "id": "issue"})
	a.history.plan(object{"sessionUpdate": "plan", "entries": []any{object{"status": "pending", "content": "private plan"}}}, child{}, true)
	a.changed(false)
	row, other := a.summary(), peer.summary()
	body := encoded(row)
	if row.ManualPending != 1 || *row.DelegatedTo != "peer" || row.ReviewIssues != 1 || !bytes.Contains(body, []byte(`"plan_done":0`)) || bytes.Contains(body, []byte("private")) {
		t.Fatal("wrong summary shape")
	}
	if _, err := s.act(object{"action": "acknowledge_review", "id": "lead", "report": "issue", "turn": float64(0)}); err != nil {
		t.Fatal(err)
	}
	if next := a.summary(); next.Revision <= row.Revision || next.ReviewIssues != 0 || !bytes.Equal(encoded(row), body) || peer.summary() != other {
		t.Fatal("revision isolation")
	}
	a.history.finish("interrupted", "")
	a.changed(false)
	if bytes.Contains(encoded(a.summary()), []byte("plan_done")) {
		t.Fatal("finished plan leaked into next revision")
	}
}

func TestConcurrentListSnapshots(t *testing.T) {
	s := &Service{changed: make(chan struct{}), order: []string{"a"}}
	a := &conversation{s: s, id: "a"}
	s.agents = map[string]*conversation{"a": a}
	var group sync.WaitGroup
	group.Go(func() {
		for range 100 {
			s.mu.Lock()
			a.changed(a.history.chunk("agent", "x", child{}))
			s.mu.Unlock()
		}
	})
	for _, path := range []string{"/v1/agents", "/v1/agents?id=a"} {
		group.Go(func() {
			for range 100 {
				rr := httptest.NewRecorder()
				s.list(rr, httptest.NewRequest("GET", path, nil))
				var snap struct {
					Revision uint64
					Agents   []struct{ Revision uint64 }
					Detail   *struct{ Messages []struct{ Text string } }
				}
				if err := json.Unmarshal(rr.Body.Bytes(), &snap); err != nil || len(snap.Agents) != 1 || snap.Revision != snap.Agents[0].Revision {
					t.Error("inconsistent snapshot")
					return
				}
				if snap.Detail != nil && snap.Revision > 0 && (len(snap.Detail.Messages) != 1 || uint64(len(snap.Detail.Messages[0].Text)) != snap.Revision) {
					t.Error("detail out of sync")
					return
				}
			}
		})
	}
	group.Wait()
}

// One active conversation advances while others retain their histories.
// Include HTTP serialization and the response buffer, excluding ACP I/O.
func BenchmarkAgentList(b *testing.B) {
	for _, n := range []int{1, 16, 32} {
		b.Run(strconv.Itoa(n), func(b *testing.B) {
			s := &Service{agents: map[string]*conversation{}, changed: make(chan struct{})}
			for i := 0; i < n; i++ {
				id := strconv.Itoa(i)
				a := &conversation{s: s, id: id, name: "Example", state: "idle", scope: scope{"Example", "/tmp/sample"}}
				s.order = append(s.order, id)
				s.agents[id] = a
				for range 128 {
					a.history.add("agent", "Previously completed turn", nil)
				}
				a.changed(false)
			}
			req := httptest.NewRequest("GET", "/v1/agents", nil)
			a := s.agents["0"]
			a.state = "running"
			b.ReportAllocs()
			for b.Loop() {
				a.changed(true)
				out := httptest.NewRecorder()
				s.list(out, req)
				if out.Code != 200 {
					b.Fatal(out.Code)
				}
				b.SetBytes(int64(out.Body.Len()))
			}
		})
	}
}

func TestRemovingWorkerInvalidatesLeadWithQueuedReport(t *testing.T) {
	dir, err := pin(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	defer dir.file.Close()
	s := &Service{changed: make(chan struct{}), order: []string{"lead", "worker"}}
	lead := &conversation{s: s, id: "lead", state: "running", outgoing: map[string]*delegation{}, dir: dir, send: make(chan object, 1)}
	worker := &conversation{s: s, id: "worker", state: "idle", dir: dir, send: make(chan object, 1), cancel: func() {}}
	s.agents = map[string]*conversation{"lead": lead, "worker": worker}
	if err := lead.delegate(worker, "check", false, nil); err != nil {
		t.Fatal(err)
	}
	worker.incoming.collect("result", true)
	if !worker.finish(object{"stopReason": "end_turn"}) {
		t.Fatal("worker completion")
	}
	before := lead.summary()
	if before.DelegatedTo == nil || *before.DelegatedTo != "worker" {
		t.Fatal("expected queued report")
	}
	for _, action := range []string{"end", "remove"} {
		if _, err := s.act(object{"action": action, "id": "worker", "turn": float64(worker.turn)}); err != nil {
			t.Fatal(err)
		}
	}
	if after := lead.summary(); after.DelegatedTo != nil || after.Revision <= before.Revision {
		t.Fatal("removed worker still in lead summary")
	}
	if !lead.finish(object{"stopReason": "end_turn"}) || len(lead.send) != 1 {
		t.Fatal("queued report lost")
	}
}
