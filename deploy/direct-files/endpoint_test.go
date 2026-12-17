package g0files

import (
	"bufio"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestDirectPublish(t *testing.T) {
	for _, mode := range []string{"ok", "digest", "conflict", "disconnect"} {
		t.Run(mode, func(t *testing.T) {
			dir := t.TempDir()
			dest := filepath.Join(dir, "sample")
			receipt := ""
			if mode != "disconnect" {
				sum := "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
				if mode == "digest" {
					sum = strings.Repeat("0", 64)
				}
				receipt = fmt.Sprintf("{\"state\":\"sent\",\"bytes\":3,\"sha256\":%q}\n", sum)
			}
			err := directReceive(DirectCommand{}, dest, bufio.NewScanner(strings.NewReader(receipt)), func(raw any) error {
				e := raw.(DirectEvent)
				if e.State == "ready" {
					if mode == "conflict" {
						if err := os.WriteFile(dest, []byte("keep"), 0600); err != nil {
							return err
						}
					}
					return os.WriteFile(e.Stage, []byte("abc"), 0644)
				}
				return nil
			})
			data, _ := os.ReadFile(dest)
			if mode == "ok" && runtime.GOOS != "windows" {
				info, e := os.Stat(dest)
				if e != nil || info.Mode().Perm() != 0600 {
					t.Fatal("新文件权限不正确", e)
				}
			}
			if mode == "ok" && (err != nil || string(data) != "abc") || mode != "ok" && err == nil || mode == "conflict" && string(data) != "keep" {
				t.Fatalf("publish %v %q", err, data)
			}
			if found, _ := filepath.Glob(filepath.Join(dir, ".screen-control-direct-*")); len(found) != 0 {
				t.Fatal("暂存未清理")
			}
		})
	}
}
