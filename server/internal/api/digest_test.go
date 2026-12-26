package api

import (
	"encoding/hex"
	"testing"
)

func TestPythonReceiptDigest(t *testing.T) {
	payload := map[string]any{
		"key":    "review-check-abc",
		"argv":   []string{"a -", "中文🤝", "<html>\t\b\f\x00\x7f\v\n", "\\\""},
		"review": map[string]any{"turn": 0, "create": true, "other": nil},
	}
	const want = "ed655392a92093903ee7ea059f65662305a5a244dab26c745cdd3f2eea7bd7aa"
	if got := hex.EncodeToString(Digest(payload)); got != want {
		t.Errorf("receipt digest %s, want %s", got, want)
	}
}
