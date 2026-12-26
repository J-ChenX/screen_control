// This file is built into the fleet portal's existing authenticated bridge.
package g0bridge

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type nativeLease struct {
	ID           string `json:"id"`
	Capability   string `json:"capability"`
	LeaseSeconds int    `json:"leaseSeconds"`
}

// Snapshot on the legacy client starts CPU, memory and GPU jobs. Use only
// the same live inventory that authorizes file and desktop sessions.
type FleetInventory struct{ MeshClient }

func (m FleetInventory) Snapshot(ctx context.Context) ([]Device, error) {
	return m.Devices(ctx)
}

type waylandBridge struct {
	x11      bool
	agent    string
	operator string
	client   *http.Client
}

// Only the operator's fixed environment may select credential destinations.
// Reject aliases, URLs and duplicates before loading any operator secret.
func desktopHosts() (map[string]netip.Addr, error) {
	hosts := make(map[string]netip.Addr)
	seen := make(map[netip.Addr]bool)
	tailnet := netip.MustParsePrefix("100.64.0.0/10")
	for _, id := range []string{"nix", "echova", "lerrem", "jiang-chenx"} {
		name := "SCREEN_CONTROL_NEXT_" + strings.ToUpper(strings.ReplaceAll(id, "-", "_")) + "_IP"
		ip, err := netip.ParseAddr(os.Getenv(name))
		if err != nil || !tailnet.Contains(ip) || seen[ip] {
			return nil, errors.New("missing, invalid or duplicate Tailscale IPv4 in " + name)
		}
		seen[ip] = true
		hosts[id] = ip
	}
	return hosts, nil
}

// Attach only to the private fleet handler. The existing middleware checks Origin
// and resolves the actual socket peer against the registered Tailscale devices.
func (s *Server) WithWaylandDesktops(next http.Handler, version, revision string) http.Handler {
	hosts, err := desktopHosts()
	if err != nil {
		panic(err)
	}
	root := http.NewServeMux()
	s.registerDirectFiles(root)
	s.registerClipboard(root, hosts["lerrem"])
	agents := make(map[string]*waylandBridge)
	for id, ip := range hosts {
		port := "18445"
		if id == "nix" {
			port = "8445"
		}
		agents[id] = s.registerWaylandDesktop(root, id, "http://"+net.JoinHostPort(ip.String(), port))
	}
	root.Handle("/api/v1/versions", s.versionHandler(buildInfo{Version: version, Revision: revision}, agents))
	root.Handle("/", next)
	return root
}

func (s *Server) registerWaylandDesktop(root *http.ServeMux, target, address string) *waylandBridge {
	dir := os.Getenv("CREDENTIALS_DIRECTORY")
	if !filepath.IsAbs(dir) {
		panic("missing absolute CREDENTIALS_DIRECTORY")
	}
	token, err := os.ReadFile(filepath.Join(dir, target+"-operator"))
	if err != nil || len(strings.TrimSpace(string(token))) < 32 {
		panic("missing desktop service credential for " + target)
	}
	dialer := &net.Dialer{Timeout: 4 * time.Second}
	b := &waylandBridge{
		x11:      target == "lerrem",
		agent:    address,
		operator: strings.TrimSpace(string(token)),
		client: &http.Client{
			Transport:     &http.Transport{DialContext: dialer.DialContext},
			Timeout:       19 * time.Second,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
	}
	prefix := "/api/v1/wayland/" + target
	mux := http.NewServeMux()
	handle := func(w http.ResponseWriter, r *http.Request) {
		source, ok := s.resolveDevice(w, r, requestID())
		if !ok {
			return
		}
		if source == target {
			http.Error(w, "不能控制当前设备", http.StatusForbidden)
			return
		}
		b.serve(w, r, sessionOwner(r, source))
	}
	mux.HandleFunc("POST "+prefix+"/session", handle)
	mux.HandleFunc("POST "+prefix+"/session/{id}/offer", handle)
	mux.HandleFunc("POST "+prefix+"/session/{id}/input", handle)
	mux.HandleFunc("DELETE "+prefix+"/session/{id}", handle)
	root.Handle(prefix+"/", s.withHeaders(mux))
	return b
}

func (b *waylandBridge) call(ctx context.Context, method, path, token string, body []byte) ([]byte, int, error) {
	req, err := http.NewRequestWithContext(ctx, method, b.agent+path, bytes.NewReader(body))
	if err != nil {
		return nil, 0, err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	if len(body) > 0 {
		req.Header.Set("Content-Type", "application/json")
	}
	res, err := b.client.Do(req)
	if err != nil {
		return nil, 0, err
	}
	defer res.Body.Close()
	data, err := io.ReadAll(io.LimitReader(res.Body, (128<<10)+1))
	if len(data) > 128<<10 {
		err = errors.New("response too large")
	}
	return data, res.StatusCode, err
}

// Bind the agent's short-lived capability to the authenticated portal owner.
// The target agent remains authoritative for exclusivity, revocation and expiry.
func (b *waylandBridge) leaseTag(id, owner, capability string) []byte {
	mac := hmac.New(sha256.New, []byte(b.operator))
	_ = json.NewEncoder(mac).Encode([5]string{"screen-control/lease/v1", b.agent, id, owner, capability})
	return mac.Sum(nil)
}

// The X11 agent normally resolves browser mDNS candidates using its HTTP peer.
// Through the portal the peer is the bridge, so substitute the authenticated
// browser socket's tailnet IP before forwarding the offer.
func x11BrowserOffer(body []byte, remote string) ([]byte, error) {
	var offer struct {
		SDP     string `json:"sdp"`
		Monitor string `json:"monitor,omitempty"`
	}
	if err := json.Unmarshal(body, &offer); err != nil {
		return nil, err
	}
	host, _, err := net.SplitHostPort(remote)
	if err != nil {
		return nil, err
	}
	ip := net.ParseIP(host).To4()
	if ip == nil || ip[0] != 100 || ip[1] < 64 || ip[1] > 127 {
		return body, nil
	}
	lines := strings.Split(strings.ReplaceAll(offer.SDP, "\r\n", "\n"), "\n")
	for i, line := range lines {
		if !strings.HasPrefix(line, "a=candidate:") {
			continue
		}
		fields := strings.Fields(line)
		if len(fields) >= 8 && strings.EqualFold(fields[2], "udp") && fields[6] == "typ" && fields[7] == "host" && strings.HasSuffix(strings.ToLower(fields[4]), ".local") {
			fields[4] = ip.String()
			lines[i] = strings.Join(fields, " ")
		}
	}
	offer.SDP = strings.Join(lines, "\r\n")
	return json.Marshal(offer)
}

func (b *waylandBridge) serve(w http.ResponseWriter, r *http.Request, owner string) {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 64<<10))
	if err != nil {
		http.Error(w, "请求过大", http.StatusRequestEntityTooLarge)
		return
	}
	id := r.PathValue("id")
	path := "/session"
	token := b.operator
	if id != "" {
		bearer, present := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		capability, encoded, signed := strings.Cut(bearer, ".")
		tag, err := base64.RawURLEncoding.DecodeString(encoded)
		if !present || !signed || capability == "" || err != nil || !hmac.Equal(tag, b.leaseTag(id, owner, capability)) {
			http.Error(w, "会话不属于当前设备或凭据无效", http.StatusForbidden)
			return
		}
		path += "/" + id
		if r.Method != http.MethodDelete {
			token = capability
			if strings.HasSuffix(r.URL.Path, "/offer") {
				path += "/offer"
				if b.x11 {
					body, err = x11BrowserOffer(body, r.RemoteAddr)
					if err != nil {
						http.Error(w, "无效的视频协商请求", http.StatusBadRequest)
						return
					}
				}
			} else {
				path += "/input"
			}
		}
	}
	data, code, err := b.call(r.Context(), r.Method, path, token, body)
	if err != nil {
		http.Error(w, "目标桌面服务不可达", http.StatusBadGateway)
		return
	}
	if code >= 300 {
		http.Error(w, http.StatusText(code), code)
		return
	}
	if id == "" {
		var lease nativeLease
		if json.Unmarshal(data, &lease) != nil || lease.ID == "" || lease.Capability == "" || lease.LeaseSeconds <= 0 {
			http.Error(w, "无效的会话响应", http.StatusBadGateway)
			return
		}
		tag := b.leaseTag(lease.ID, owner, lease.Capability)
		lease.Capability += "." + base64.RawURLEncoding.EncodeToString(tag)
		data, _ = json.Marshal(lease)
	}

	if len(data) > 0 {
		w.Header().Set("Content-Type", "application/json")
	}
	w.WriteHeader(code)
	if len(data) > 0 {
		_, _ = w.Write(data)
	}
}
