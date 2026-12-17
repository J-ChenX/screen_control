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
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
bash deploy/direct-files/build-client.sh bridge/web "$tmp/client"
client="$tmp/client/dist/portal"
SCREEN_CONTROL_NEXT_FILE_CLIENT="$client" bash deploy/build-fleet.sh "$client" "$out/fleet"
if [[ ${2:-} != --web-only ]]; then
    bash deploy/wayland-portal/build.sh bridge "$out/screen-control-next-fleet-wayland" "$out/direct" "$out/probes"
fi
