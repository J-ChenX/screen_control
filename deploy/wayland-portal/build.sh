#!/usr/bin/env bash
# Build from bridge/ or a matching external checkout, leaving both untouched.
set -euo pipefail
src=$(realpath "${1:?matching portal source required}")
output=$(realpath -m "${2:?output binary required}")
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# 仅覆盖 Next 进程和一次性探针。旧桥接源码保持原样，匹配失败时中止构建。
mkdir "$tmp/network"
(cd "$src" && cp --parents internal/g0network/probe.go internal/g0bridge/network.go \
    cmd/screen-control-network-probe/main.go "$tmp/network/")
patch -s --batch --forward --fuzz=0 -p1 -d "$tmp/network" < "$here/../network/probe.patch"
python3 - "$src" "$here" "$tmp" <<'PY'
import json, sys
from pathlib import Path
src, here, tmp = map(Path, sys.argv[1:])
main = src / 'cmd/screen-control/version.go'
text = main.read_text()
changes = {
    'api := bridge.Handler()': 'api := bridge.WithWaylandDesktops(bridge.Handler(), nextVersion, nextRevision)',
    'var identityResolver *peer.Resolver': 'mesh = g0bridge.FleetInventory{MeshClient: mesh}\n\t\tvar identityResolver *peer.Resolver',
}
# The bundled bridge predates the private GPU report endpoints.
bundled = src == here.parents[1] / 'bridge'
if not bundled:
    changes.update({
        'windowsGPU := new(g0bridge.WindowsGPUReports)': '',
        'bridge.SetWindowsGPUReports(windowsGPU, identityResolver != nil)': '',
        'publicBridge.SetWindowsGPUReports(windowsGPU, false)': '',
    })
for old, new in changes.items():
    if text.count(old) != 1:
        raise SystemExit('Unexpected portal wiring: ' + old)
    text = text.replace(old, new)
patched = tmp / 'version.go'
patched.write_text(text)
files = {str(main): str(patched)}
for cmd in ('screen-control', 'screen-control-files', 'screen-control-network-probe'):
    files[str(src / 'cmd' / cmd / 'version_cli.go')] = str(here / 'version_cli.go')
for file in (tmp / 'network').rglob('*.go'):
    files[str(src / file.relative_to(tmp / 'network'))] = str(file)
for name in ('verified_ping.go', 'lan.go', 'lan_linux.go', 'lan_windows.go'):
    files[str(src / 'internal/g0network' / name)] = str(here.parent / 'network' / name)
for package in ('g0network', 'g0bridge'):
    test = package + '_next_test.go'
    files[str(src / 'internal' / package / test)] = str(here.parent / 'network' / test)
for name in ('wayland.go','wayland_test.go', 'versions.go', 'versions_test.go',
             'direct_files.go','clipboard.go','clipboard_test.go',
             'clipboard_content.go', 'clipboard_content_test.go', 'clipboard_history.go', 'clipboard_history_test.go',
             'clipboard_actions.go', 'clipboard_actions_test.go'):
    files[str(src / 'internal/g0bridge' / name)] = str(here / name)
for name in ('endpoint.go', 'endpoint_test.go', 'publish_linux.go', 'publish_windows.go'):
    files[str(src / 'internal/g0files' / name)] = str(here.parent / 'direct-files' / name)
(tmp / 'overlay.json').write_text(json.dumps({'Replace': files}))
# Keep the upstream tests for the old bridge intact. In the Next executable
# remove its sampling implementation, including the SSH command and cpuinfo job.
release = files.copy()
bridge = src / 'internal/g0bridge'
cache = bridge / 'metrics_cache.go'
head, signature, _ = cache.read_text().partition('func (c *meshClient) Snapshot(ctx context.Context) ([]Device, error) {')
if not signature:
    raise SystemExit('Unexpected snapshot implementation')
(tmp / cache.name).write_text(head + signature + '\nreturn c.Devices(ctx)\n}\n')
release[str(cache)] = str(tmp / cache.name)
server = bridge / 'server.go'
handler = server.read_text()
route = 'mux.HandleFunc("POST /api/v1/metrics/gpu", s.handleWindowsGPUReport)'
if handler.count(route) != (0 if bundled else 1):
    raise SystemExit('Unexpected GPU handler')
(tmp / server.name).write_text(handler.replace(route, ''))
release[str(server)] = str(tmp / server.name)
(tmp / 'release.json').write_text(json.dumps({'Replace': release}))
files[str(src / 'cmd/screen-control-files/main.go')] = str(here.parent / 'direct-files/main.go')
(tmp / 'direct.json').write_text(json.dumps({'Replace': files}))
PY
stamp=$(python3 "$here/../../ops/version.py" show)
read -r version revision <<< "$stamp"
if [[ "$src" != "$(realpath "$here/../../bridge")" ]]; then revision=external; fi
flags="-s -w -X main.nextVersion=$version -X main.nextRevision=$revision"
cd "$src"
go test -overlay "$tmp/overlay.json" ./internal/g0network ./internal/g0bridge ./internal/g0files
go test -overlay "$tmp/release.json" ./internal/g0bridge -run 'Test(Fleet|Clipboard|Current|Wayland|Network)'
go build -trimpath -ldflags="$flags -X main.version=$version -X main.commit=$revision" -overlay "$tmp/release.json" -o "$output" ./cmd/screen-control
if LC_ALL=C grep -aqE 'portal-metrics|SCREEN_CONTROL_METRICS_SSH_TARGETS|/api/v1/metrics/gpu' "$output"; then
    echo "Legacy hardware collectors still linked" >&2
    exit 1
fi
if [[ -n ${3:-} ]]; then
    for platform in linux windows; do
        suffix=""
        [[ "$platform" != windows ]] || suffix=".exe"
        CGO_ENABLED=0 GOOS="$platform" GOARCH=amd64 go build -trimpath -ldflags="$flags" -overlay "$tmp/direct.json" -o "$3/$platform/screen-control-direct$suffix" ./cmd/screen-control-files
    done
fi

if [[ -n ${4:-} ]]; then
    mkdir -p "$4"
    for platform in linux windows; do
        suffix=""
        [[ "$platform" != windows ]] || suffix=".exe"
        mkdir -p "$4/$platform"
        CGO_ENABLED=0 GOOS="$platform" GOARCH=amd64 go build -trimpath -ldflags="$flags" \
            -overlay "$tmp/release.json" -o "$4/$platform/screen-control-network-probe$suffix" ./cmd/screen-control-network-probe
    done
fi
