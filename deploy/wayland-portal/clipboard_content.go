package g0bridge

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
	"unicode/utf8"
)

// The SyncClipboard endpoint and credentials are fixed on the portal host.
// Browser requests never supply an upstream path, raw content hash or filename.
type clipboardReader struct {
	base      string
	client    *http.Client
	authorize func(*http.Request) error
	key       []byte
	changes   *atomic.Uint64
}

func newClipboardReader(gateway string) clipboardReader {
	return clipboardReader{
		base: "http://127.0.0.1:5033",
		client: &http.Client{Transport: &http.Transport{MaxIdleConnsPerHost: 4, IdleConnTimeout: 15 * time.Second},
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }},
		authorize: func(req *http.Request) error { return clipboardAuth(req, gateway) },
		key:       []byte(randomHex(32)), changes: new(atomic.Uint64),
	}
}

var errProfile = errors.New("sync profile unavailable")

func clipboardAuth(req *http.Request, gateway string) error {
	home, err := os.UserHomeDir()
	if err != nil {
		return errProfile
	}
	var config struct {
		Account       struct{ AccountType, AccountId string }
		SavedAccounts struct {
			SyncClipboard map[string]struct{ UserName, Password, RemoteURL string }
		}
	}
	raw, err := os.ReadFile(filepath.Join(home, ".config", "SyncClipboard", "SyncClipboard.json"))
	if err != nil || json.Unmarshal(bytes.TrimPrefix(raw, []byte{0xef, 0xbb, 0xbf}), &config) != nil || config.Account.AccountType != "SyncClipboard" {
		return errProfile
	}
	account := config.SavedAccounts.SyncClipboard[config.Account.AccountId]
	if account.UserName == "" || account.Password == "" || (account.RemoteURL != gateway && account.RemoteURL != gateway+"/") {
		return errProfile
	}
	req.SetBasicAuth(account.UserName, account.Password)
	return nil
}

func (c clipboardReader) get(ctx context.Context, path string, limit int64) ([]byte, error) {
	return c.request(ctx, path, nil, limit)
}

func (c clipboardReader) request(ctx context.Context, path string, form url.Values, limit int64) ([]byte, error) {
	method := http.MethodGet
	var body io.Reader
	if form != nil {
		method, body = http.MethodPost, strings.NewReader(form.Encode())
	}
	return c.exchange(ctx, method, path, body, "application/x-www-form-urlencoded", limit)
}

func (c clipboardReader) exchange(ctx context.Context, method, path string, body io.Reader, mime string, limit int64) ([]byte, error) {
	req, err := http.NewRequestWithContext(ctx, method, c.base+path, body)
	if err != nil || c.authorize(req) != nil {
		return nil, errProfile
	}
	if body != nil {
		req.Header.Set("Content-Type", mime)
	}
	resp, err := c.client.Do(req)
	if err != nil {
		return nil, errProfile
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusConflict || resp.StatusCode == http.StatusNotFound {
		return nil, errChanged
	}
	if resp.StatusCode != 200 {
		return nil, errProfile
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil || int64(len(data)) > limit {
		return nil, errProfile
	}
	return data, nil
}

type clipboardView struct {
	ID      string `json:"id,omitempty"`
	Kind    string `json:"kind"`
	Version string `json:"version"`
	Text    string `json:"text,omitempty"`
	Image   string `json:"image,omitempty"`
	Size    int64  `json:"size,omitempty"`
	Limited bool   `json:"limited,omitempty"`
}

type syncProfile struct {
	Type, Hash, Text string
	HasData          bool
	Size             int64
}

func (c clipboardReader) current(ctx context.Context, known string) (clipboardView, error) {
	changes := c.changes.Load()
	raw, err := c.get(ctx, "/SyncClipboard.json", 2<<20)
	var p syncProfile
	if err != nil || json.Unmarshal(raw, &p) != nil || p.Size < 0 {
		return clipboardView{}, errProfile
	}
	mac := hmac.New(sha256.New, c.key)
	mac.Write(raw)
	mac.Write([]byte(strconv.FormatUint(changes, 10)))
	version := hex.EncodeToString(mac.Sum(nil))
	if known == version {
		return clipboardView{Kind: "Unchanged", Version: known}, nil
	}
	// Removing a history item does not replace the current OS clipboard.
	// The upstream current pointer can still reference a deleted record.
	if path := p.historyPath(); path != "" && (p.Text != "" || p.HasData) {
		record, err := c.lookup(ctx, path)
		if errors.Is(err, errChanged) {
			return clipboardView{Kind: "Empty", Version: version}, nil
		}
		if err != nil {
			return clipboardView{}, err
		}
		if *record.IsDeleted {
			return clipboardView{Kind: "Empty", Version: version}, nil
		}
	}
	view, err := c.renderProfile(ctx, p, false)
	view.Version = version
	return view, err
}

func (c clipboardReader) renderProfile(ctx context.Context, p syncProfile, thumb bool) (clipboardView, error) {
	const maxPreview = 12 << 20
	view := clipboardView{ID: c.profileKey(p), Kind: p.Type, Size: p.Size, Text: p.Text}
	switch p.Type {
	case "Text":
		if !p.HasData {
			return view, nil
		}
	case "Image":
	case "File", "Group", "Files", "Unknown", "Empty":
		return view, nil
	default:
		return clipboardView{}, errProfile
	}
	if !p.HasData || p.Size > maxPreview {
		view.Limited = true
		return view, nil
	}
	if _, err := hex.DecodeString(p.Hash); err != nil || len(p.Hash) != 64 {
		return clipboardView{}, errProfile
	}
	payload, err := c.get(ctx, "/api/history/"+p.Type+"-"+p.Hash+"/data", maxPreview)
	if err != nil {
		return clipboardView{}, errProfile
	}
	if p.Type == "Text" {
		if !utf8.Valid(payload) {
			return clipboardView{}, errProfile
		}
		view.Text = string(payload)
		return view, nil
	}
	switch mime := http.DetectContentType(payload); mime {
	case "image/png", "image/jpeg", "image/gif", "image/webp":
		if thumb {
			payload, mime = smallImage(payload, mime)
			if len(payload) == 0 {
				view.Limited = true
				return view, nil
			}
		}
		view.Image = "data:" + mime + ";base64," + base64.StdEncoding.EncodeToString(payload)
	default:
		view.Limited = true
	}
	return view, nil
}

var clipboardRoutes = []string{"current", "history", "preview", "copy", "delete"}

func (s *Server) currentClipboard(reader clipboardReader) http.Handler {
	mux := http.NewServeMux()
	slots := make(chan struct{}, 2)
	writes := make(chan struct{}, 1)
	index := new(historyIndex)
	handle := func(w http.ResponseWriter, r *http.Request) {
		id := requestID()
		source, ok := s.resolveDevice(w, r, id)
		if !ok {
			return
		}
		if !remoteTargetDeviceID(source) {
			http.Error(w, "仅限四台登记电脑", 403)
			return
		}
		var input struct {
			Known    string `json:"known"`
			ID       string `json:"id"`
			Thumb    bool   `json:"thumb"`
			Revision *int64 `json:"revision"`
			Confirm  bool   `json:"confirm"`
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 192))
		decoder.DisallowUnknownFields()
		if r.URL.RawQuery != "" || r.Header.Get("Content-Type") != "application/json" || decoder.Decode(&input) != nil || decoder.Decode(new(any)) != io.EOF || len(input.Known) > 64 || len(input.ID) > 64 {
			http.Error(w, "请求无效", 400)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 6*time.Second)
		defer cancel()
		select {
		case slots <- struct{}{}:
			defer func() { <-slots }()
		case <-ctx.Done():
			http.Error(w, "稍后重试", 503)
			return
		}
		var view any
		var err error
		switch r.URL.Path {
		case "/api/v1/clipboard/current":
			view, err = reader.current(ctx, input.Known)
		case "/api/v1/clipboard/history":
			view, err = index.list(ctx, reader)
		case "/api/v1/clipboard/preview":
			view, err = index.preview(ctx, reader, input.ID, input.Thumb)
		case "/api/v1/clipboard/copy", "/api/v1/clipboard/delete":
			remove := r.URL.Path == "/api/v1/clipboard/delete"
			if len(input.ID) != 64 || input.Revision == nil || *input.Revision < 0 || input.Confirm != remove || input.Thumb || input.Known != "" {
				http.Error(w, "请核对操作和所选记录", 400)
				return
			}
			select {
			case writes <- struct{}{}:
				defer func() { <-writes }()
			default:
				s.writeError(w, 429, id, "CLIPBOARD_BUSY", "正在处理其他剪贴板操作")
				return
			}
			view, err = index.apply(ctx, reader, input.ID, *input.Revision, remove)
			if err != nil {
				if errors.Is(err, errChanged) {
					s.writeError(w, 409, id, "CLIPBOARD_CHANGED", "记录已更新或删除，请重新选择")
				} else {
					s.writeError(w, 502, id, "CLIPBOARD_WRITE_FAILED", "未能确认操作结果，请刷新核对")
				}
				return
			}
		}
		if err != nil {
			s.writeError(w, 502, id, "CLIPBOARD_UNAVAILABLE", "无法读取同步内容")
			return
		}
		s.writeJSON(w, 200, id, view, nil)
	}
	for _, path := range clipboardRoutes {
		mux.HandleFunc("POST /api/v1/clipboard/"+path, handle)
	}
	return mux
}
