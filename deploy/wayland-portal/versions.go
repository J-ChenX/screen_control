package g0bridge

import (
	"context"
	"encoding/json"
	"net/http"
	"regexp"
	"sync"
	"time"
)

type buildInfo struct {
	Version  string `json:"version"`
	Revision string `json:"revision"`
	SHA256   string `json:"sha256,omitempty"`
}

type agentResult struct {
	Build  *buildInfo `json:"build,omitempty"`
	Status string     `json:"status"`
}

var (
	releaseNumber = regexp.MustCompile(`^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc\.[1-9][0-9]*)?$`)
	buildRevision = regexp.MustCompile(`^(unknown|[0-9a-f]{40}([0-9a-f]{24})?(-dirty)?)$`)
	binaryDigest  = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

func (b *waylandBridge) agentVersion(ctx context.Context) agentResult {
	data, status, err := b.call(ctx, http.MethodGet, "/version", b.operator, nil)
	switch {
	case err != nil:
		return agentResult{Status: "unreachable"}
	case status == 404:
		return agentResult{Status: "unsupported"}
	case status == 401 || status == 403:
		return agentResult{Status: "denied"}
	}
	// Never forward a raw upstream response, error message or arbitrary fields.
	var build buildInfo
	if status != 200 || json.Unmarshal(data, &build) != nil ||
		len(build.Version) > 48 || !releaseNumber.MatchString(build.Version) ||
		!buildRevision.MatchString(build.Revision) ||
		(build.SHA256 != "" && !binaryDigest.MatchString(build.SHA256)) {
		return agentResult{Status: "invalid"}
	}
	return agentResult{Status: "ok", Build: &build}
}

// Read only the four configured agents, including the caller's own machine.
// This handler never goes through the desktop session or input paths.
func (s *Server) versionHandler(portal buildInfo, agents map[string]*waylandBridge) http.Handler {
	var busy sync.Mutex
	mux := http.NewServeMux()
	mux.HandleFunc("POST /api/v1/versions", func(w http.ResponseWriter, r *http.Request) {
		id := requestID()
		if _, ok := s.resolveDevice(w, r, id); !ok {
			return
		}
		if r.URL.RawQuery != "" || r.ContentLength != 0 {
			s.writeError(w, 400, id, "INVALID_REQUEST", "仅支持查询登记设备")
			return
		}
		if !busy.TryLock() {
			s.writeError(w, 429, id, "BUSY", "正在查询版本，请稍后重试")
			return
		}
		defer busy.Unlock()
		ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
		defer cancel()
		results := make(map[string]agentResult, len(agents))
		var wg sync.WaitGroup
		var mu sync.Mutex
		for name, agent := range agents {
			wg.Go(func() {
				result := agent.agentVersion(ctx)
				mu.Lock()
				results[name] = result
				mu.Unlock()
			})
		}
		wg.Wait()
		s.writeJSON(w, 200, id, map[string]any{"portal": portal, "agents": results, "checked": time.Now().UTC()}, nil)
	})
	return s.withHeaders(mux)
}
