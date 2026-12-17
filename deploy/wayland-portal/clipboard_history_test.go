package g0bridge

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"image"
	"image/png"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestClipboardHistoryTable(t *testing.T) {
	active := func(n int) map[string]any {
		return map[string]any{"hash": fmt.Sprintf("%064x", n), "type": "Text", "text": fmt.Sprint("example ", n), "isDeleted": false, "lastAccessed": "2026-12-17T08:11:11.09674+00:00"}
	}
	deleted := active(12)
	deleted["isDeleted"] = true
	calls := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		enc := json.NewEncoder(w)
		switch r.URL.Path {
		case "/api/history/statistics":
			_ = enc.Encode(map[string]int{"activeCount": 3})
		case "/api/history/query":
			if r.Method != "POST" || r.PostFormValue("sortByLastAccessed") != "true" {
				t.Error("wrong form")
			}
			switch r.PostFormValue("page") {
			case "1":
				_ = enc.Encode([]any{active(1), deleted})
			case "2":
				_ = enc.Encode([]any{active(1), active(2)})
			case "3":
				_ = enc.Encode([]any{active(3)})
			default:
				t.Error("unnecessary page")
			}
		case "/api/history/Text-" + fmt.Sprintf("%064x", 1):
			_ = enc.Encode(active(1))
		case "/api/history/Text-" + fmt.Sprintf("%064x", 2):
			removed := active(2)
			removed["isDeleted"] = true
			_ = enc.Encode(removed)
		default:
			t.Error("unexpected upstream path")
		}
	}))
	defer server.Close()
	reader := newClipboardReader("http://100.64.0.20:5055")
	reader.base = server.URL
	reader.authorize = func(*http.Request) error { return nil }
	s := NewServerWithIdentity(nil, fakeIdentity("nix"), nil)
	handler := s.withHeaders(s.currentClipboard(reader))
	request := func(path, body string, want int) *httptest.ResponseRecorder {
		r := httptest.NewRequest("POST", "/api/v1/clipboard/"+path, strings.NewReader(body))
		r.Header.Set("Origin", "http://127.0.0.1:5173")
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		if w.Code != want || w.Header().Get("Cache-Control") != "no-store" || strings.Contains(w.Body.String(), strings.Repeat("0", 32)) {
			t.Fatalf("unexpected response %d", w.Code)
		}
		return w
	}
	request("preview", `{"id":"../invalid"}`, 502)
	request("history", `{"path":"other"}`, 400)
	if calls != 0 {
		t.Fatal("browser controlled the path")
	}
	w := request("history", "{}", 200)
	var result struct{ Data []historyRow }
	if json.Unmarshal(w.Body.Bytes(), &result) != nil || len(result.Data) != 3 || calls != 5 {
		t.Fatal("incomplete history")
	}
	for i, row := range result.Data {
		if row.Text != fmt.Sprint("example ", i+1) || row.Used.IsZero() {
			t.Fatal("history out of order")
		}
	}
	request("preview", fmt.Sprintf(`{"id":%q}`, result.Data[0].ID), 200)
	request("preview", fmt.Sprintf(`{"id":%q}`, result.Data[1].ID), 502)
}

func TestClipboardHistoryNoSilentTruncation(t *testing.T) {
	for _, mode := range []string{"empty", "repeat", "changed"} {
		t.Run(mode, func(t *testing.T) {
			stats := 0
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/api/history/statistics" {
					stats++
					count := 2
					if mode == "empty" {
						count = 0
					}
					if mode == "changed" && stats > 1 {
						count = 1
					}
					fmt.Fprintf(w, `{"activeCount":%d}`, count)
					return
				}
				fmt.Fprint(w, `[{"hash":"example","type":"Text","text":"a","isDeleted":false}]`)
			}))
			defer server.Close()
			reader := newClipboardReader("http://100.64.0.20:5055")
			reader.base = server.URL
			reader.authorize = func(*http.Request) error { return nil }
			rows, err := new(historyIndex).list(context.Background(), reader)
			if mode == "repeat" && err == nil {
				t.Fatal("accepted partial list")
			}
			if mode != "repeat" && (err != nil || rows == nil || (mode == "changed" && len(rows) != 1) || (mode == "empty" && len(rows) != 0)) {
				t.Fatal("bad retry or empty list")
			}
		})
	}
}

func TestClipboardThumbnail(t *testing.T) {
	var buf bytes.Buffer
	im := image.NewRGBA(image.Rect(0, 0, 800, 600))
	encoder := png.Encoder{CompressionLevel: png.NoCompression}
	if encoder.Encode(&buf, im) != nil {
		t.Fatal("fixture")
	}
	payload, mime := smallImage(buf.Bytes(), "image/png")
	cfg, _, err := image.DecodeConfig(bytes.NewReader(payload))
	if err != nil || mime != "image/jpeg" || cfg.Width > 192 || cfg.Height > 108 || cfg.Width*3 != cfg.Height*4 {
		t.Fatal("unexpected thumbnail")
	}
}
