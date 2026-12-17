#!/usr/bin/env bash
# Run in the registered X11 desktop user's account after media-runtime.sh.
set -euo pipefail
binary=${1:?Usage: install-service.sh BINARY TAILNET_IP FLEET_IP_PORT}
address=${2:?Pass the local Tailscale IPv4 address}
fleet=${3:?Pass the fleet address and port}
here=$(cd "$(dirname "$0")" && pwd)
config="$HOME/.config/screen-control-next"
program="$HOME/.local/libexec/screen-control-next"
umask 077
test -x "$binary"
test -s "$config/x11-media.env"
test "$(tailscale ip -4)" = "$address"
install -d "$config" "$(dirname "$program")" "$HOME/.config/systemd/user"
if [[ ! -e "$config/operator" ]]; then
    key=$(mktemp "$config/operator.XXXXXX")
    openssl rand -hex 32 > "$key"
    ln "$key" "$config/operator" || test -s "$config/operator"
    rm -f "$key"
fi
temp=$(mktemp "$config/service.env.XXXXXX")
cat > "$temp" <<EOF
SCREEN_CONTROL_NEXT_BACKEND=x11
SCREEN_CONTROL_NEXT_LISTEN=$address:18445
SCREEN_CONTROL_NEXT_FLEET=$fleet
SCREEN_CONTROL_NEXT_TTL=300
SCREEN_CONTROL_NEXT_PYTHON=/usr/bin/python3
EOF
mv "$temp" "$config/service.env"
stage=$(mktemp "$(dirname "$program")/screen-control-next.XXXXXX")
install -m 0755 "$binary" "$stage"
mv "$stage" "$program"
install -m 0644 "$here/../screen-control-next.service" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable screen-control-next.service
systemctl --user restart screen-control-next.service
