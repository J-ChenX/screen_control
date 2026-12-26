package g0bridge

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
)

func TestFleetVersions(t *testing.T) {
	var calls atomic.Int32
	agent := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.Method != "GET" || r.URL.Path != "/version" {
			t.Error("unexpected desktop request")
		}
		switch r.Header.Get("Authorization") {
		case "Bearer local":
			_, _ = w.Write([]byte(`{"version":"0.2.0-rc.1","revision":"` + strings.Repeat("a", 40) + `-dirty","sha256":"` + strings.Repeat("b", 64) + `","extra":"secret"}`))
		case "Bearer old":
			http.Error(w, "secret", 404)
		case "Bearer wrong":
			http.Error(w, "secret", 403)
		case "Bearer malformed":
			_, _ = w.Write([]byte(`{"version":"0.2.0","revision":"secret"}`))
		default:
			t.Error("unexpected credential")
		}
	}))
	defer agent.Close()
	bridges := make(map[string]*waylandBridge)
	for id, operator := range map[string]string{"nix": "local", "lerrem": "old", "echova": "wrong", "jiang-chenx": "malformed"} {
		bridges[id] = &waylandBridge{agent: agent.URL, operator: operator, client: agent.Client()}
	}
	const origin = "http://localhost:5173"
	const path = "/api/v1/versions"
	portal := buildInfo{Version: "0.2.0", Revision: "unknown"}
	request := func(source, from, url string, want int) string {
		t.Helper()
		s := NewServerWithIdentity(&fakeMesh{}, fakeIdentity(source), nil)
		w := httptest.NewRecorder()
		r := httptest.NewRequest("POST", url, nil)
		r.Header.Set("Origin", from)
		s.versionHandler(portal, bridges).ServeHTTP(w, r)
		if w.Code != want || w.Header().Get("Cache-Control") != "no-store" || strings.Contains(w.Body.String(), "secret") {
			t.Fatalf("unexpected response %d %s", w.Code, w.Body.String())
		}
		return w.Body.String()
	}
	request("unknown", origin, path, 403)
	request("nix", "", path, 403)
	request("nix", origin, path+"?target=nix", 400)
	if calls.Load() != 0 {
		t.Fatal("untrusted request reached agents")
	}
	result := request("nix", origin, path, 200)
	var res struct {
		Data struct {
			Portal buildInfo
			Agents map[string]agentResult
		}
	}
	if json.Unmarshal([]byte(result), &res) != nil || res.Data.Portal != portal || calls.Load() != 4 {
		t.Fatal(result)
	}
	for id, want := range map[string]string{"nix": "ok", "lerrem": "unsupported", "echova": "denied", "jiang-chenx": "invalid"} {
		if res.Data.Agents[id].Status != want {
			t.Fatal(result)
		}
	}
	if info := res.Data.Agents["nix"].Build; info == nil || info.Version != "0.2.0-rc.1" || len(info.SHA256) != 64 {
		t.Fatal(result)
	}
	agent.Close()
	if bridges["nix"].agentVersion(t.Context()).Status != "unreachable" {
		t.Error("unreachable agent reported as an old build")
	}
}
