package deploy

import (
	"encoding/json"
	"testing"
)

func TestExclusivePort(t *testing.T) {
	const name = "node.example.ts.net:8443"
	const target = "unix:/private/remote.sock"
	for _, tc := range []struct {
		config          string
		needs, conflict bool
	}{
		{`{}`, true, false},
		{`{"TCP":{"8443":{"HTTPS":true}},"Web":{"node.example.ts.net:8443":{"Handlers":{"/":{"Proxy":"unix:/private/remote.sock"}}}}}`, false, false},
		{`{"Foreground":{"other":{"TCP":{"8443":{}}}}}`, false, true},
		{`{"AllowFunnel":{"node.example.ts.net:8443":true}}`, false, true},
		{`{"TCP":{"8443":{"HTTPS":true}},"Web":{"node.example.ts.net:8443":{"Handlers":{"/":{"Proxy":"unix:/private/host.sock"}}}}}`, false, true},
	} {
		var s serveConfig
		if err := json.Unmarshal([]byte(tc.config), &s); err != nil {
			t.Fatal(err)
		}
		n, e := s.needed(name, target)
		if n != tc.needs || (e != nil) != tc.conflict {
			t.Fatal(tc.config, n, e)
		}
	}
}
