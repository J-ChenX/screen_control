#!/usr/bin/env bash
# Assemble only in a new directory. Never read a locally installed portal or file client.
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(realpath -m "${1:?Usage: deploy/build-next.sh NEW_DIRECTORY [--web-only]}")
if (( $# > 2 )) || [[ ${2:-} != "" && ${2:-} != --web-only ]]; then
    echo 'Usage: deploy/build-next.sh NEW_DIRECTORY [--web-only]' >&2
    exit 2
fi
mkdir "$out"
# An unignored output inside the checkout is itself a local change.
touch "$out/VERSION"
stamp=$(python3 ops/version.py show)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
bash deploy/direct-files/build-client.sh bridge/web "$tmp/client"
client="$tmp/client/dist/portal"
SCREEN_CONTROL_NEXT_FILE_CLIENT="$client" bash deploy/build-fleet.sh "$client" "$out/fleet"
if [[ ${2:-} != --web-only ]]; then
    bash deploy/wayland-portal/build.sh bridge "$out/screen-control-next-fleet-wayland" "$out/direct" "$out/probes"
fi
# Keep the manifest outside the served directory. Cargo builds are separate.
if [[ "$(python3 ops/version.py show)" != "$stamp" ]]; then
    echo "Source revision changed during assembly. Build again in a clean checkout with output outside the repository." >&2
    exit 1
fi
printf '%s\n' "$stamp" > "$out/VERSION"
(
    cd "$out"
    find . -type f ! -path ./SHA256SUMS -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS
)
