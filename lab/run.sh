#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
CHROME_HEADLESS_DIR="${CHROME_HEADLESS_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-linux64}"
[[ -x "$CHROME_HEADLESS_DIR/chrome-headless-shell" ]] || { echo "请用 CHROME_HEADLESS_DIR 指定 Chromium 测试程序目录" >&2; exit 1; }
toolchain="$(awk -F'"' '/^channel = / {print $2}' rust-toolchain.toml)"
rustup run "$toolchain" cargo build --locked
docker build -q --build-arg SCREEN_CONTROL_LAB_BASE -f lab/Dockerfile -t screen-control-next-lab:local lab >/dev/null
network="$(docker network create --internal "sc-next-$(cat /proc/sys/kernel/random/uuid)")"
container="sc-next-${network:0:16}"
cleanup() {
    docker rm -f "$container" >/dev/null 2>&1 || true
    docker network rm "$network" >/dev/null
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
timeout 120 docker run --rm --name "$container" --network "$network" --cap-drop ALL \
    --security-opt no-new-privileges --memory 2g --cpus 3 --pids-limit 512 --shm-size 256m \
    --mount "type=bind,source=$PWD/target/debug/screen-control-next,target=/app/agent,readonly" \
    --mount "type=bind,source=$PWD/lab,target=/lab,readonly" \
    --mount "type=bind,source=$(realpath "$CHROME_HEADLESS_DIR"),target=/opt/chromium,readonly" \
    screen-control-next-lab:local bash /lab/start.sh
