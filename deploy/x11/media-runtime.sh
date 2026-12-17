#!/usr/bin/env bash
# Install the WebRTC and XTest Python bindings for a Jammy x86_64 user service.
set -euo pipefail
root="${1:-$HOME/.local/share/screen-control-next/x11-media}"
mkdir -p "$root"/{debs,root,plugins}
root="$(realpath "$root")"
cd "$root/debs"
packages=(gir1.2-gst-plugins-base-1.0 gir1.2-gst-plugins-bad-1.0 gstreamer1.0-plugins-bad gstreamer1.0-nice
          libgstreamer-plugins-bad1.0-0 libnice10 libsrtp2-1 libgupnp-igd-1.0-4 libgupnp-1.2-1 libgssdp-1.2-0
          python3-xlib python3-gst-1.0)
apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=15 download "${packages[@]}"
for deb in *.deb; do dpkg-deb -x "$deb" "$root/root"; done
lib="$root/root/usr/lib/$(dpkg-architecture -qDEB_HOST_MULTIARCH)"
for plugin in dtls nice srtp webrtc; do
    ln -sfn "$lib/gstreamer-1.0/libgst$plugin.so" "$root/plugins/libgst$plugin.so"
done
config="$HOME/.config/screen-control-next"
install -d -m 700 "$config"
umask 077
cat > "$config/x11-media.env" <<EOF
LD_LIBRARY_PATH=$lib
GI_TYPELIB_PATH=$lib/girepository-1.0
GST_PLUGIN_PATH=$root/plugins
GST_REGISTRY=$root/registry.bin
PYTHONPATH=$root/root/usr/lib/python3/dist-packages
EOF
set -a
source "$config/x11-media.env"
set +a
gst-inspect-1.0 webrtcbin >/dev/null
/usr/bin/python3 - <<'PY'
import gi
from Xlib.ext import xtest
gi.require_version("GstWebRTC", "1.0")
gi.require_version("GstSdp", "1.0")
from gi.repository import GstWebRTC, GstSdp
PY
