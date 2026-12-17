package g0bridge

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestClipboardBoundary(t *testing.T) {
	for _, tc := range []struct {
		peer, origin, method, body string
		want                       int
	}{
		{"unknown", "http://127.0.0.1:5173", "POST", "{}", 403},
		{"nix", "https://invalid.example", "POST", "{}", 403},
		{"nix", "http://127.0.0.1:5173", "GET", "", 405},
		{"nix", "http://127.0.0.1:5173", "POST", `{"command":"test"}`, 400},
		{"nix", "http://127.0.0.1:5173", "POST", "{}{}", 400},
		{"nix", "http://127.0.0.1:5173", "POST", "{}", 200},
	} {
		s := NewServerWithIdentity(nil, fakeIdentity(tc.peer), nil)
		calls := 0
		handler := s.withHeaders(s.clipboardHandler(func() clipboardSnapshot {
			calls++
			return clipboardSnapshot{Checked: time.Now(), Clients: map[string]*clipboardClient{"nix": nil}}
		}))
		r := httptest.NewRequest(tc.method, "/api/v1/clipboard/status", strings.NewReader(tc.body))
		r.Header.Set("Origin", tc.origin)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		if w.Code != tc.want || w.Header().Get("Cache-Control") != "no-store" || (calls == 1) != (tc.want == 200) {
			t.Fatalf("%+v: %d calls=%d", tc, w.Code, calls)
		}
		if tc.want == 200 && !strings.Contains(w.Body.String(), `"nix":null`) {
			t.Error("missing client must stay unknown")
		}
	}
}

func TestClipboardSharedSnapshot(t *testing.T) {
	s := NewServerWithIdentity(nil, fakeIdentity("echova"), nil)
	var calls atomic.Int32
	handler := s.clipboardHandler(func() clipboardSnapshot {
		calls.Add(1)
		return clipboardSnapshot{Checked: time.Now()}
	})
	var group sync.WaitGroup
	for range 8 {
		group.Add(1)
		go func() {
			defer group.Done()
			handler.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("POST", "/api/v1/clipboard/status", strings.NewReader("{}")))
		}()
	}
	group.Wait()
	if calls.Load() != 1 {
		t.Fatal("concurrent probes repeated")
	}
}

func TestClipboardProjection(t *testing.T) {
	for _, raw := range []string{`{"host":"nix"}`, `{"host":"lerrem","secret":"x"}`, `{"host":"lerrem","instances":-1}`, `{"host":"lerrem"} {}`} {
		if readClipboardClient("lerrem", strings.NewReader(raw)) != nil {
			t.Error("unexpected probe accepted")
		}
	}
	got := readClipboardClient("jiang-chenx", strings.NewReader(`{"host":"Jiang_ChenX","instances":1,"direct":true,"settings":{"enabled":true}}`))
	if got == nil || got.Host != "jiang-chenx" || !got.Direct || !got.Settings.Enabled {
		t.Fatal("valid client rejected")
	}
}

func TestClipboardEndpoint(t *testing.T) {
	for status, want := range map[int]string{401: "challenge", 200: "unexpected", 302: "unexpected", 500: "unexpected"} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/api/version" || r.Header.Get("Authorization") != "" {
				t.Error("unexpected outbound request")
			}
			w.Header().Set("Location", "/other")
			w.WriteHeader(status)
		}))
		got := clipboardEndpoint(context.Background(), server.URL)
		server.Close()
		if got != want {
			t.Errorf("status %d: %s", status, got)
		}
		if clipboardEndpoint(context.Background(), server.URL) != "unreachable" {
			t.Fatal("closed server reported ready")
		}
	}
}
