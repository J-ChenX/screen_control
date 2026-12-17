package g0bridge

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCurrentProfileOnly(t *testing.T) {
	hash := strings.Repeat("a", 64)
	profile := `{"type":"Image","hash":"` + hash + `","hasData":true,"size":8,"text":"sample.png"}`
	payloads := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/SyncClipboard.json":
			_, _ = w.Write([]byte(profile))
		case "/api/history/Image-" + hash:
			fmt.Fprintf(w, `{"type":"Image","hash":%q,"isDeleted":false}`, hash)
		case "/api/history/Image-" + hash + "/data":
			payloads++
			_, _ = w.Write([]byte("\x89PNG\r\n\x1a\n"))
		default:
			t.Error("unexpected profile read")
		}
	}))
	defer server.Close()
	reader := newClipboardReader("http://100.64.0.20:5055")
	reader.base = server.URL
	reader.authorize = func(*http.Request) error { return nil }
	ctx := context.Background()
	image, err := reader.current(ctx, "")
	if err != nil || !strings.HasPrefix(image.Image, "data:image/png;base64,") {
		t.Fatal("image unavailable")
	}
	same, err := reader.current(ctx, image.Version)
	if err != nil || same.Kind != "Unchanged" || same.Image != "" || payloads != 1 {
		t.Fatal("downloaded unchanged image")
	}
	profile = `{"type":"Text","text":"<b>中文</b>\nsecond line"}`
	text, err := reader.current(ctx, image.Version)
	if err != nil || text.Text != "<b>中文</b>\nsecond line" {
		t.Fatal("text changed")
	}
	profile = `{"type":"Image","hash":"../other","hasData":true}`
	if _, err = reader.current(ctx, ""); err == nil {
		t.Fatal("accepted arbitrary history key")
	}
	profile = `{"type":"File","text":"sample.txt","hasData":true}`
	file, err := reader.current(ctx, "")
	if err != nil || file.Text != "sample.txt" || payloads != 1 {
		t.Fatal("unexpected file access")
	}
	profile = `{"type":"Image","hasData":true,"size":99999999}`
	large, err := reader.current(ctx, "")
	if err != nil || !large.Limited {
		t.Fatal("unbounded image")
	}
}

func TestCurrentClipboardVisibility(t *testing.T) {
	reads := 0
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		reads++
		_ = json.NewEncoder(w).Encode(map[string]string{"type": "Text", "text": "synthetic", "hash": "private-hash"})
	}))
	defer upstream.Close()
	reader := newClipboardReader("http://100.64.0.20:5055")
	reader.base = upstream.URL
	reader.authorize = func(*http.Request) error { return nil }
	const origin = "http://127.0.0.1:5173"
	for _, tc := range []struct {
		device, origin, body string
		want                 int
	}{
		{"nix", "https://invalid.example", "{}", 403},
		{"unknown", origin, "{}", 403},
		{"xiaomi-15", origin, "{}", 403},
		{"nix", origin, `{"path":"/api/history"}`, 400},
		{"lerrem", origin, "{}", 200},
	} {
		s := NewServerWithIdentity(nil, fakeIdentity(tc.device), nil)
		r := httptest.NewRequest("POST", "/api/v1/clipboard/current", strings.NewReader(tc.body))
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("Origin", tc.origin)
		w := httptest.NewRecorder()
		s.withHeaders(s.currentClipboard(reader)).ServeHTTP(w, r)
		if w.Code != tc.want || w.Header().Get("Cache-Control") != "no-store" || strings.Contains(w.Body.String(), "private-hash") ||
			strings.Contains(w.Body.String(), "synthetic") != (tc.want == 200) {
			t.Fatalf("visibility error %d", w.Code)
		}
	}
	if reads != 1 {
		t.Fatal("rejected request reached server")
	}
}

func TestClipboardProfileBoundToConfiguredGateway(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("USERPROFILE", home)
	dir := filepath.Join(home, ".config", "SyncClipboard")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	const gateway = "http://100.64.0.20:5055"
	for _, remote := range []string{gateway, gateway + "/", "http://100.64.0.30:5055", gateway + "/extra", gateway + "@example.invalid"} {
		profile := fmt.Sprintf(`{"Account":{"AccountType":"SyncClipboard","AccountId":"one"},"SavedAccounts":{"SyncClipboard":{"one":{"UserName":"example","Password":"fixture","RemoteURL":%q}}}}`, remote)
		if err := os.WriteFile(filepath.Join(dir, "SyncClipboard.json"), []byte(profile), 0600); err != nil {
			t.Fatal(err)
		}
		request := httptest.NewRequest("GET", "http://127.0.0.1:5033/", nil)
		err := newClipboardReader(gateway).authorize(request)
		_, _, authorized := request.BasicAuth()
		valid := remote == gateway || remote == gateway+"/"
		if authorized != valid || (err == nil) != valid {
			t.Errorf("incorrect profile binding for %s", remote)
		}
	}
}
