package g0bridge

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestClipboardRowActions(t *testing.T) {
	hash := strings.Repeat("A", 64)
	version := 0
	removed := false
	writes := 0
	failWrite := false
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		row := map[string]any{"type": "Text", "hash": hash, "text": "synthetic", "version": version, "isDeleted": removed, "lastAccessed": "2026-12-17T08:29:15Z"}
		enc := json.NewEncoder(w)
		switch r.Method + " " + r.URL.Path {
		case "GET /api/history/statistics":
			_ = enc.Encode(map[string]int{"activeCount": 1})
		case "POST /api/history/query":
			_ = enc.Encode([]any{row})
		case "GET /api/history/Text-" + hash, "GET /SyncClipboard.json":
			_ = enc.Encode(row)
		case "PUT /SyncClipboard.json", "PATCH /api/history/Text/" + hash:
			writes++
			var data map[string]any
			if json.NewDecoder(r.Body).Decode(&data) != nil || r.Header.Get("Content-Type") != "application/json" {
				t.Error("invalid request")
			}
			if failWrite {
				w.WriteHeader(503)
				return
			}
			if r.Method == "PUT" {
				if len(data) != 3 || data["type"] != "Text" || data["hash"] != hash || data["hasData"] != true {
					t.Error("copy must only reference existing content")
				}
			} else {
				if len(data) != 2 || data["isDelete"] != true || data["version"] != float64(version+1) {
					t.Error("unexpected deletion")
				}
				removed = true
			}
			version++
		default:
			t.Error("unexpected API call")
			w.WriteHeader(400)
		}
	}))
	defer server.Close()
	reader := newClipboardReader("http://100.64.0.20:5055")
	reader.base = server.URL
	reader.authorize = func(*http.Request) error { return nil }
	s := NewServerWithIdentity(nil, fakeIdentity("nix"), nil)
	handler := s.withHeaders(s.currentClipboard(reader))
	post := func(path, body string, want int) string {
		r := httptest.NewRequest("POST", "/api/v1/clipboard/"+path, strings.NewReader(body))
		r.Header.Set("Origin", "http://127.0.0.1:5173")
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		if w.Code != want || w.Header().Get("Cache-Control") != "no-store" || strings.Contains(w.Body.String(), hash) {
			t.Fatalf("%s status=%d want=%d", path, w.Code, want)
		}
		return w.Body.String()
	}
	var result struct{ Data []historyRow }
	if json.Unmarshal([]byte(post("history", "{}", 200)), &result) != nil || len(result.Data) != 1 || result.Data[0].Revision == nil {
		t.Fatal("unavailable revision")
	}
	id := result.Data[0].ID
	copyBody := fmt.Sprintf(`{"id":%q,"revision":0}`, id)
	del := func(v int) string { return fmt.Sprintf(`{"id":%q,"revision":%d,"confirm":true}`, id, v) }
	post("delete", copyBody, 400)
	post("copy", `{"id":"bad"}`, 400)
	post("delete", `{"id":"../clear","confirm":true,"revision":1}`, 400)
	post("copy", fmt.Sprintf(`{"id":%q,"revision":0}`, strings.Repeat("a", 64)), 409)
	post("delete", del(3), 409)
	if writes != 0 {
		t.Fatal("invalid request modified server")
	}
	failWrite = true
	post("copy", copyBody, 502)
	failWrite = false
	if !strings.Contains(post("copy", copyBody, 200), `"revision":1`) {
		t.Fatal("copy not acknowledged")
	}
	post("delete", del(0), 409)
	if removed {
		t.Fatal("stale confirmation accepted")
	}
	var current struct{ Data clipboardView }
	_ = json.Unmarshal([]byte(post("current", "{}", 200)), &current)
	if current.Data.Text != "synthetic" {
		t.Fatal("missing copy")
	}
	post("delete", del(1), 200)
	post("delete", del(1), 409)
	if !removed || writes != 3 {
		t.Fatal("unexpected write count")
	}
	if !strings.Contains(post("current", fmt.Sprintf(`{"known":%q}`, current.Data.Version), 200), `"kind":"Empty"`) {
		t.Fatal("removed row reappeared")
	}
}

func TestClipboardWriteBoundary(t *testing.T) {
	for _, tc := range []struct{ device, origin string }{
		{"unknown", "http://127.0.0.1:5173"},
		{"xiaomi-15", "http://127.0.0.1:5173"},
		{"lerrem", "https://invalid.example"},
	} {
		s := NewServerWithIdentity(nil, fakeIdentity(tc.device), nil)
		reader := newClipboardReader("http://100.64.0.20:5055")
		reader.authorize = func(*http.Request) error { t.Fatal("upstream access"); return errProfile }
		handler := s.withHeaders(s.currentClipboard(reader))
		for _, verb := range []string{"copy", "delete"} {
			r := httptest.NewRequest("POST", "/api/v1/clipboard/"+verb, strings.NewReader("{}"))
			r.Header.Set("Content-Type", "application/json")
			r.Header.Set("Origin", tc.origin)
			w := httptest.NewRecorder()
			handler.ServeHTTP(w, r)
			if w.Code != 403 {
				t.Fatal("write did not enforce identity/origin")
			}
		}
	}
}
