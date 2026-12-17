package g0bridge

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

type inventoryOnly struct{ fakeMesh }

func (*inventoryOnly) Snapshot(context.Context) ([]Device, error) {
	panic("legacy hardware sampling invoked")
}

func TestFleetDoesNotCollectMetrics(t *testing.T) {
	client := &inventoryOnly{fakeMesh{devices: []Device{{ID: "nix", State: "online"}}}}
	server := NewServerWithIdentity(FleetInventory{client}, fakeIdentity("nix"), nil)
	w := httptest.NewRecorder()
	server.Handler().ServeHTTP(w, httptest.NewRequest("GET", "/api/v1/control/snapshot", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), "online") || strings.Contains(w.Body.String(), "metrics") {
		t.Fatal("expected inventory without metrics")
	}
	w = httptest.NewRecorder()
	request := httptest.NewRequest("POST", "/api/v1/metrics/gpu", nil)
	request.Header.Set("Origin", "http://127.0.0.1:5173")
	server.Handler().ServeHTTP(w, request)
	if w.Code != 404 {
		t.Fatal("GPU ingestion enabled")
	}
}

func TestWaylandLeaseSurvivesPortalRestart(t *testing.T) {
	calls := 0
	active := false
	agent := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		want := "Bearer operator"
		if r.URL.Path == "/session/id/input" {
			want = "Bearer transient"
		}
		if r.Header.Get("Authorization") != want {
			t.Error("wrong upstream credential")
			w.WriteHeader(403)
			return
		}
		switch {
		case r.URL.Path == "/session":
			if active {
				w.WriteHeader(409)
				return
			}
			active = true
			_, _ = w.Write([]byte(`{"id":"id","capability":"transient","leaseSeconds":300}`))
		case r.Method == "DELETE" && r.URL.Path == "/session/id":
			active = false
			w.WriteHeader(204)
		case active && r.URL.Path == "/session/id/input":
			w.WriteHeader(204)
		default:
			w.WriteHeader(403)
		}
	}))
	defer agent.Close()
	bridge := func() *waylandBridge {
		return &waylandBridge{agent: agent.URL, operator: "operator", client: agent.Client()}
	}
	b := bridge()
	request := func(method, path, owner, token, id string, want int) *httptest.ResponseRecorder {
		t.Helper()
		r := httptest.NewRequest(method, path, nil)
		r.SetPathValue("id", id)
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		w := httptest.NewRecorder()
		b.serve(w, r, owner)
		if w.Code != want {
			t.Fatalf("%s %s got %d, want %d", method, path, w.Code, want)
		}
		return w
	}
	res := request("POST", "/session", "windows", "", "", 200)
	var lease nativeLease
	if err := json.Unmarshal(res.Body.Bytes(), &lease); err != nil {
		t.Fatal(err)
	}
	b = bridge()
	request("POST", "/session", "windows", "", "", 409)
	before := calls
	request("DELETE", "/session/id", "windows", "transient", "id", 403)
	request("DELETE", "/session/id", "other", lease.Capability, "id", 403)
	request("DELETE", "/session/other", "windows", lease.Capability, "other", 403)
	if calls != before {
		t.Fatal("invalid bearer reached target")
	}
	request("POST", "/session/id/input", "windows", lease.Capability, "id", 204)
	request("DELETE", "/session/id", "windows", lease.Capability, "id", 204)
	request("DELETE", "/session/id", "windows", lease.Capability, "id", 204)
	request("POST", "/session/id/input", "windows", lease.Capability, "id", 403)
	request("POST", "/session", "windows", "", "", 200)
}

func TestX11BrowserOfferUsesBrowserSocketForMDNS(t *testing.T) {
	sdp := "v=0\r\na=candidate:1 1 UDP 100 browser.local 55000 typ host\r\na=candidate:2 1 UDP 90 100.64.1.2 46000 typ host\r\n"
	body, _ := json.Marshal(map[string]string{"sdp": sdp, "monitor": "HDMI-2"})
	result, err := x11BrowserOffer(body, "100.64.0.10:45000")
	var offer struct{ SDP, Monitor string }
	if err != nil || json.Unmarshal(result, &offer) != nil || offer.Monitor != "HDMI-2" || offer.SDP != strings.Replace(sdp, "browser.local", "100.64.0.10", 1) {
		t.Fatalf("incorrect browser candidate: %s (%v)", result, err)
	}
}

func TestFleetDesktopHosts(t *testing.T) {
	t.Setenv("SCREEN_CONTROL_NEXT_NIX_IP", "100.64.0.10")
	t.Setenv("SCREEN_CONTROL_NEXT_LERREM_IP", "100.64.0.20")
	t.Setenv("SCREEN_CONTROL_NEXT_JIANG_CHENX_IP", "100.64.0.30")
	t.Setenv("SCREEN_CONTROL_NEXT_ECHOVA_IP", "100.64.0.40")
	hosts, err := desktopHosts()
	if err != nil || len(hosts) != 4 || hosts["jiang-chenx"].String() != "100.64.0.30" ||
		clipboardURL(hosts["lerrem"]) != "http://100.64.0.20:5055" {
		t.Fatalf("unexpected mapping: %v %v", hosts, err)
	}
	for _, bad := range []string{"", "127.0.0.1", "100.63.255.255", "100.128.0.1", "100.64.0.10", "100.64.0.21:5055", "test.example", "::ffff:100.64.0.10", "100.64.0.21/"} {
		t.Setenv("SCREEN_CONTROL_NEXT_LERREM_IP", bad)
		if _, err := desktopHosts(); err == nil {
			t.Errorf("accepted invalid fleet configuration %q", bad)
		}
	}
}
