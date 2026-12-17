package g0bridge

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"image"
	_ "image/gif"
	"image/jpeg"
	_ "image/png"
	"net/url"
	"strconv"
	"sync"
	"time"
)

type historyRecord struct {
	syncProfile
	LastAccessed time.Time
	CreateTime   time.Time
	Starred      bool
	IsDeleted    *bool
	Version      *int64
}

type historyRow struct {
	ID        string    `json:"id"`
	Kind      string    `json:"kind"`
	Text      string    `json:"text"`
	Size      int64     `json:"size"`
	Used      time.Time `json:"used"`
	Starred   bool      `json:"starred,omitempty"`
	NeedsData bool      `json:"needsData,omitempty"`
	Revision  *int64    `json:"revision,omitempty"`
}

// This index contains only opaque ID -> upstream profile ID. It is replaced
// after a complete read. Text and thumbnails are never stored here.
type historyIndex struct {
	mu    sync.RWMutex
	paths map[string]string
}

func (c clipboardReader) profileKey(p syncProfile) string {
	mac := hmac.New(sha256.New, c.key)
	mac.Write([]byte(p.Type + "-" + p.Hash))
	return hex.EncodeToString(mac.Sum(nil))
}

func (c clipboardReader) activeCount(ctx context.Context) (int, error) {
	raw, err := c.get(ctx, "/api/history/statistics", 16<<10)
	var stats struct{ ActiveCount *int }
	if err != nil || json.Unmarshal(raw, &stats) != nil || stats.ActiveCount == nil || *stats.ActiveCount < 0 {
		return 0, errProfile
	}
	return *stats.ActiveCount, nil
}

func (index *historyIndex) list(ctx context.Context, c clipboardReader) ([]historyRow, error) {
	// SyncClipboard 3.1.5 uses one-based form parameters. JSON silently
	// repeats page one. Deleted records also occupy slots on these pages.
	for attempt := 0; attempt < 2; attempt++ {
		count, err := c.activeCount(ctx)
		if err != nil {
			return nil, err
		}
		rows := make([]historyRow, 0)
		paths := make(map[string]string)
		seen := make(map[string]bool)
		for page := 1; len(rows) < count; page++ {
			form := url.Values{"page": {strconv.Itoa(page)}, "sortByLastAccessed": {"true"}}
			raw, err := c.request(ctx, "/api/history/query", form, 4<<20)
			var records []historyRecord
			if err != nil || json.Unmarshal(raw, &records) != nil {
				return nil, errProfile
			}
			prior := len(seen)
			for _, r := range records {
				if r.IsDeleted == nil || r.Type == "" || r.Hash == "" {
					return nil, errProfile
				}
				id := c.profileKey(r.syncProfile)
				if seen[id] {
					continue
				}
				seen[id] = true
				if *r.IsDeleted {
					continue
				}
				if r.Size < 0 {
					return nil, errProfile
				}
				used := r.LastAccessed
				if used.Before(r.CreateTime) {
					used = r.CreateTime
				}
				row := historyRow{ID: id, Kind: r.Type, Text: r.Text, Size: r.Size, Used: used, Starred: r.Starred}
				if len(r.Text) > 4096 {
					text := []rune(r.Text)
					if len(text) > 4096 {
						row.Text = string(text[:4096])
						row.NeedsData = true
					}
				}
				if (r.Type == "Image" || r.Type == "Text") && r.HasData {
					row.NeedsData = true
				}
				if path := r.historyPath(); path != "" {
					paths[id] = path
					row.Revision = r.Version
				}
				rows = append(rows, row)
			}
			if len(seen) == prior {
				break
			}
		}
		// A copy or cleanup during pagination can move the page boundary.
		// Retry once rather than presenting an incomplete list as complete.
		after, err := c.activeCount(ctx)
		if err != nil {
			return nil, err
		}
		if len(rows) != count || count != after {
			continue
		}
		index.mu.Lock()
		index.paths = paths
		index.mu.Unlock()
		return rows, nil
	}
	return nil, errProfile
}

func (p syncProfile) historyPath() string {
	if len(p.Hash) != 64 {
		return ""
	}
	if _, err := hex.DecodeString(p.Hash); err != nil {
		return ""
	}
	switch p.Type {
	case "Image", "Text", "File", "Group", "Files":
		return p.Type + "-" + p.Hash
	}
	return ""
}

func (c clipboardReader) lookup(ctx context.Context, path string) (historyRecord, error) {
	raw, err := c.get(ctx, "/api/history/"+path, 2<<20)
	if err != nil {
		return historyRecord{}, err
	}
	var record historyRecord
	if json.Unmarshal(raw, &record) != nil || record.IsDeleted == nil ||
		record.Size < 0 || record.historyPath() != path {
		return historyRecord{}, errProfile
	}
	return record, nil
}

func (index *historyIndex) resolve(ctx context.Context, c clipboardReader, id string) (historyRecord, error) {
	index.mu.RLock()
	path, ok := index.paths[id]
	index.mu.RUnlock()
	if !ok {
		return historyRecord{}, errChanged
	}
	record, err := c.lookup(ctx, path)
	if err != nil {
		return historyRecord{}, err
	}
	if *record.IsDeleted || c.profileKey(record.syncProfile) != id {
		return historyRecord{}, errChanged
	}
	return record, nil
}

func (index *historyIndex) preview(ctx context.Context, c clipboardReader, id string, thumb bool) (clipboardView, error) {
	record, err := index.resolve(ctx, c, id)
	if err != nil || (thumb && record.Type != "Image") {
		return clipboardView{}, errProfile
	}
	return c.renderProfile(ctx, record.syncProfile, thumb)
}

// Only decode bounded images, and only for visible rows. Full-size previews
// are requested separately. WebP is handled by the browser on demand.
func smallImage(data []byte, mime string) ([]byte, string) {
	if len(data) <= 16<<10 {
		return data, mime
	}
	cfg, _, err := image.DecodeConfig(bytes.NewReader(data))
	if err != nil || cfg.Height <= 0 || cfg.Width <= 0 || cfg.Width > 16_000_000/cfg.Height {
		return nil, ""
	}
	src, _, err := image.Decode(bytes.NewReader(data))
	if err != nil {
		return nil, ""
	}
	scale := max(1, float64(cfg.Width)/192, float64(cfg.Height)/108)
	w, h := max(1, int(float64(cfg.Width)/scale)), max(1, int(float64(cfg.Height)/scale))
	dst := image.NewRGBA(image.Rect(0, 0, w, h))
	for y := 0; y < h; y++ {
		for x := 0; x < w; x++ {
			dst.Set(x, y, src.At(x*cfg.Width/w, y*cfg.Height/h))
		}
	}
	var out bytes.Buffer
	if jpeg.Encode(&out, dst, &jpeg.Options{Quality: 82}) != nil {
		return nil, ""
	}
	return out.Bytes(), "image/jpeg"
}
