package g0bridge

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"math"
	"net/http"
	"time"
)

var errChanged = errors.New("history entry changed")

type clipboardReceipt struct {
	ID       string    `json:"id"`
	Revision int64     `json:"revision"`
	Used     time.Time `json:"used"`
	Removed  bool      `json:"removed"`
}

// Never write a profile supplied by a browser. Resolve a listed record in the
// local account, check its revision and re-read the result before acknowledging.
func (index *historyIndex) apply(ctx context.Context, c clipboardReader, id string, revision int64, remove bool) (clipboardReceipt, error) {
	var receipt clipboardReceipt
	r, err := index.resolve(ctx, c, id)
	if err != nil {
		return receipt, err
	}
	if r.Version == nil || *r.Version != revision || revision >= math.MaxInt32 {
		return receipt, errChanged
	}

	method, path := http.MethodPut, "/SyncClipboard.json"
	// A known profile is republished by type + hash (including existing files).
	// Require transfer data without offering a filename so the fallback for a
	// missing profile cannot create a new empty text entry.
	body := map[string]any{"type": r.Type, "hash": r.Hash, "hasData": true}
	if remove {
		method, path = http.MethodPatch, "/api/history/"+r.Type+"/"+r.Hash
		body = map[string]any{"isDelete": true, "version": revision + 1}
	}
	data, err := json.Marshal(body)
	if err != nil {
		return receipt, err
	}
	_, err = c.exchange(ctx, method, path, bytes.NewReader(data), "application/json", 16<<10)
	c.changes.Add(1)
	if err != nil {
		return receipt, err
	}

	after, err := c.lookup(ctx, r.historyPath())
	if err != nil {
		return receipt, err
	}
	if after.Version == nil || *after.Version <= revision || *after.IsDeleted != remove {
		return receipt, errChanged
	}
	if !remove {
		raw, err := c.get(ctx, "/SyncClipboard.json", 2<<20)
		var active syncProfile
		if err != nil || json.Unmarshal(raw, &active) != nil {
			return receipt, errProfile
		}
		if c.profileKey(active) != id {
			return receipt, errChanged
		}
	} else {
		index.mu.Lock()
		delete(index.paths, id)
		index.mu.Unlock()
	}
	return clipboardReceipt{ID: id, Revision: *after.Version, Used: after.LastAccessed, Removed: remove}, nil
}
