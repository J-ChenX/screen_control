#!/usr/bin/env bash
set -euo pipefail
umask 077
if [[ ${1:-} != --session ]]; then
    exec dbus-run-session -- bash /lab/start.sh --session 2>/tmp/session.log
fi
export XDG_RUNTIME_DIR
XDG_RUNTIME_DIR="$(mktemp -d)"
export WAYLAND_DISPLAY=lab-0 XDG_SESSION_TYPE=wayland GDK_BACKEND=wayland
export LIBGL_ALWAYS_SOFTWARE=1 GSK_RENDERER=cairo GTK_A11Y=none
export XDG_DATA_DIRS=/lab/share:/usr/local/share:/usr/share
export SCREEN_CONTROL_NEXT_LAB=1 SCREEN_CONTROL_NEXT_ADMIN_FILE="$XDG_RUNTIME_DIR/operator"
export PYTHONFAULTHANDLER=1
export SCREEN_CONTROL_NEXT_TTL=18
python3 -c 'import secrets; print(secrets.token_hex(32))' > "$SCREEN_CONTROL_NEXT_ADMIN_FILE"
# 此总线仅服务于一次性桌面，与宿主机总线隔离。
export DBUS_SYSTEM_BUS_ADDRESS
DBUS_SYSTEM_BUS_ADDRESS="$(dbus-daemon --session --fork --print-address=1)"
gsettings set org.gnome.desktop.interface enable-animations false
gsettings set org.gnome.desktop.interface enable-hot-corners false
pipewire >/tmp/pipewire.log 2>&1 &
wireplumber >/tmp/wireplumber.log 2>&1 &
gnome-shell --mode=screen-control-lab --headless --wayland --no-x11 --wayland-display "$WAYLAND_DISPLAY" \
    --virtual-monitor 800x600@30 --virtual-monitor 640x480@30 >/tmp/gnome.log 2>&1 &
for _ in {1..100}; do [[ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]] && break; sleep .1; done
LAB_SECONDARY=1 python3 /lab/fixture.py >/tmp/secondary.log 2>&1 &
python3 /lab/fixture.py >/tmp/fixture.log 2>&1 &
/app/agent >/tmp/agent.log 2>&1 &
/opt/chromium/chrome-headless-shell --no-sandbox --disable-dev-shm-usage --disable-gpu \
    --disable-background-networking --disable-features=WebRtcHideLocalIpsWithMdns \
    --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 \
    --user-data-dir="$XDG_RUNTIME_DIR/browser" http://127.0.0.1:8080/ >/tmp/chrome.log 2>&1 &
if ! python3 /lab/verify.py 2>&1; then
    for file in agent fixture secondary chrome gnome wireplumber pipewire; do
        echo "$file" >&1
        tail -n 10 "/tmp/$file.log" >&1
    done
    exit 1
fi
