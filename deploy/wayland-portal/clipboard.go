package g0bridge

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/netip"
	"os/exec"
	"strings"
	"sync"
	"time"
)

// Inspect only the existing desktop client's settings and sockets. Never read
// the clipboard, history database or logs. Only these fields can leave the host.
const linuxClipboard = `
import json, os, pathlib, socket, subprocess, urllib.parse
def run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=2)
pid = run("pgrep", "-x", "-u", str(os.getuid()), "SyncClipboard.D")
if pid.returncode not in (0, 1):
    raise SystemExit(1)
pids = pid.stdout.split()
sockets = run("ss", "-Htnp", "state", "established")
sockets.check_returncode()
peers = [row.split()[3].replace("[::ffff:", "").replace("]", "")
         for row in sockets.stdout.splitlines() if any("pid="+p+"," in row for p in pids)]
# Match the client's own HTTP proxy to an established socket. A generic
# loopback connection (IPC or another service) is not evidence of a proxy.
def connected_proxy(pid):
    try:
        env = pathlib.Path("/proc",pid,"environ").read_bytes().split(b"\0")
        for item in env:
            name,_,value = item.partition(b"=")
            if name.lower() != b"http_proxy": continue
            proxy = urllib.parse.urlsplit(value.decode())
            if proxy.hostname in ("localhost","127.0.0.1") and "127.0.0.1:"+str(proxy.port) in peers:
                return True
    except (OSError, ValueError):
        pass
    return False
result = dict(host=socket.gethostname(), instances=len(pids),
              direct="{{gateway}}:5055" in peers, proxy=len(pids)==1 and connected_proxy(pids[0]))
try:
    cfg = json.loads((pathlib.Path.home()/".config/SyncClipboard/SyncClipboard.json").read_text(encoding="utf-8-sig"))
    s, h, a = cfg["SyncService"], cfg["History"], cfg["Account"]
    url = urllib.parse.urlsplit(cfg["SavedAccounts"][a["AccountType"]][a["AccountId"]]["RemoteURL"])
    result["settings"] = dict(server=a["AccountType"]=="SyncClipboard" and url.hostname=="{{gateway}}" and url.port==5055,
        enabled=s["SyncSwitchOn"], push=s["PushSwitchOn"], pull=s["PullSwitchOn"],
        history=h["EnableHistory"] and h["EnableSyncHistory"])
except (OSError, KeyError, ValueError, TypeError, AttributeError):
    pass
print(json.dumps(result))
`

const windowsClipboard = `
$ErrorActionPreference = 'Stop'
$clients = @(Get-Process -Name SyncClipboard -ErrorAction SilentlyContinue)
$peers = @(Get-NetTCPConnection | Where-Object { $_.State -eq 'Established' -and $clients.Id -contains $_.OwningProcess })
$result = @{host=$env:COMPUTERNAME; instances=$clients.Count
    direct=[bool]($peers | Where-Object { $_.RemoteAddress -eq '{{gateway}}' -and $_.RemotePort -eq 5055 })}
try {
    Set-StrictMode -Version 2
    $cfg = Get-Content -LiteralPath (Join-Path $env:APPDATA 'SyncClipboard\SyncClipboard.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $s = $cfg.SyncService
    $h = $cfg.History
    $a = $cfg.Account
    $url = [uri]$cfg.SavedAccounts.($a.AccountType).($a.AccountId).RemoteURL
    $result.settings = @{server=($a.AccountType -eq 'SyncClipboard' -and $url.Host -eq '{{gateway}}' -and $url.Port -eq 5055)
        enabled=$s.SyncSwitchOn; push=$s.PushSwitchOn; pull=$s.PullSwitchOn
        history=($h.EnableHistory -and $h.EnableSyncHistory)}
} catch {}
$result | ConvertTo-Json -Compress
`

type clipboardSettings struct {
	Server  bool `json:"server"`
	Enabled bool `json:"enabled"`
	Push    bool `json:"push"`
	Pull    bool `json:"pull"`
	History bool `json:"history"`
}

type clipboardClient struct {
	Host      string             `json:"host"`
	Instances int                `json:"instances"`
	Direct    bool               `json:"direct"`
	Proxy     bool               `json:"proxy"`
	Settings  *clipboardSettings `json:"settings"`
}

func readClipboardClient(id string, output io.Reader) *clipboardClient {
	var result clipboardClient
	decoder := json.NewDecoder(output)
	decoder.DisallowUnknownFields()
	if decoder.Decode(&result) != nil || decoder.Decode(new(any)) != io.EOF ||
		strings.ReplaceAll(strings.ToLower(result.Host), "_", "-") != id || result.Instances < 0 {
		return nil
	}
	result.Host = id
	return &result
}

func (s *Server) probeClipboard(ctx context.Context, id string, gateway netip.Addr) *clipboardClient {
	script := linuxClipboard
	var cmd *exec.Cmd
	if id == "lerrem" {
		cmd = exec.CommandContext(ctx, "/usr/bin/python3", "-I", "-")
	} else {
		if s.network == nil || s.network.targets[id] == "" {
			return nil
		}
		command := "/usr/bin/python3 -I -"
		if id == "jiang-chenx" {
			command = "powershell.exe -NoLogo -NoProfile -NonInteractive -Command -"
			script = "& {\n" + windowsClipboard + "\n}\n\n"
		}
		cmd = exec.CommandContext(ctx, "ssh", networkSSHArgs(s.network.targets[id], command)...)
	}
	var output limitedNetworkOutput
	// Only a validated numeric address can be interpolated into the fixed script.
	cmd.Stdin = strings.NewReader(strings.ReplaceAll(script, "{{gateway}}", gateway.String()))
	cmd.Stdout = &output
	cmd.WaitDelay = 250 * time.Millisecond
	if cmd.Run() != nil {
		return nil
	}
	return readClipboardClient(id, &output)
}

// The private /api/version endpoint normally challenges anonymous requests.
// Do not send credentials, follow redirects or equate a challenge with successful sync.
func clipboardEndpoint(ctx context.Context, base string) string {
	client := http.Client{Transport: &http.Transport{DisableKeepAlives: true}, Timeout: 2 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, base+"/api/version", nil)
	if err != nil {
		return "unknown"
	}
	resp, err := client.Do(req)
	if err != nil {
		return "unreachable"
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusUnauthorized {
		return "challenge"
	}
	return "unexpected"
}

type clipboardSnapshot struct {
	Checked time.Time                   `json:"checked"`
	Local   string                      `json:"local"`
	Gateway string                      `json:"gateway"`
	Clients map[string]*clipboardClient `json:"clients"`
}

func clipboardURL(gateway netip.Addr) string {
	return "http://" + gateway.String() + ":5055"
}

func (s *Server) clipboardSnapshot(gateway netip.Addr) clipboardSnapshot {
	ctx, cancel := context.WithTimeout(context.Background(), 6*time.Second)
	defer cancel()
	snapshot := clipboardSnapshot{Clients: make(map[string]*clipboardClient)}
	var wg sync.WaitGroup
	var mu sync.Mutex
	wg.Add(2)
	go func() { defer wg.Done(); snapshot.Local = clipboardEndpoint(ctx, "http://127.0.0.1:5033") }()
	go func() { defer wg.Done(); snapshot.Gateway = clipboardEndpoint(ctx, clipboardURL(gateway)) }()
	for _, id := range []string{"lerrem", "echova", "nix", "jiang-chenx"} {
		wg.Add(1)
		go func() {
			defer wg.Done()
			result := s.probeClipboard(ctx, id, gateway)
			mu.Lock()
			snapshot.Clients[id] = result
			mu.Unlock()
		}()
	}
	wg.Wait()
	snapshot.Checked = time.Now().UTC()
	return snapshot
}

func (s *Server) registerClipboard(root *http.ServeMux, gateway netip.Addr) {
	root.Handle("/api/v1/clipboard/status", s.withHeaders(s.clipboardHandler(func() clipboardSnapshot { return s.clipboardSnapshot(gateway) })))
	content := s.withHeaders(s.currentClipboard(newClipboardReader(clipboardURL(gateway))))
	for _, path := range clipboardRoutes {
		root.Handle("/api/v1/clipboard/"+path, content)
	}
}

func (s *Server) clipboardHandler(probe func() clipboardSnapshot) http.Handler {
	var mu sync.Mutex
	var latest clipboardSnapshot
	mux := http.NewServeMux()
	mux.HandleFunc("POST /api/v1/clipboard/status", func(w http.ResponseWriter, r *http.Request) {
		reqID := requestID()
		source, ok := s.resolveDevice(w, r, reqID)
		if !ok {
			return
		}
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 64))
		if err != nil || !bytes.Equal(bytes.TrimSpace(body), []byte("{}")) || r.URL.RawQuery != "" {
			s.writeError(w, 400, reqID, "INVALID_REQUEST", "仅支持检查登记设备")
			return
		}
		// Share a single bounded probe between open tabs; no background polling.
		mu.Lock()
		if time.Since(latest.Checked) >= 8*time.Second {
			latest = probe()
		}
		snapshot := latest
		mu.Unlock()
		s.writeJSON(w, 200, reqID, map[string]any{"source": source, "snapshot": snapshot}, nil)
	})
	return mux
}
