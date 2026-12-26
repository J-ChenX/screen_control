#!/usr/bin/env bash
# Assemble a Next workspace with the desktop/file clients matched to the registered agents.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
portal=${1:?pass the installed bridge portal directory}
output=${2:?pass a new release directory}
test -f "$portal/index.html"
test -d "$portal/assets"
stamp=$(python3 "$root/ops/version.py" show)
read -r version revision <<< "$stamp"
mkdir "$output"
cp -r "$portal/assets" "$output/assets"
cp "$root/web/logo.svg" "$root/web/workbench.css" "$root/web/workbench.js" "$root/web/fleet/"{index.html,fleet.css,fleet.js,clipboard.html,clipboard.css,clipboard.js,clipboard-history.js,desktop.css,wayland-navigation.js} "$output/"
sed -i "s/{{version}}/$version/g; s/{{revision}}/$revision/g" "$output/index.html"
for device in echova nix jiang-chenx lerrem; do
    mkdir -p "$output/devices/$device"
    sed 's|</head>|<link rel="stylesheet" href="/desktop.css">\n  <script src="/wayland-navigation.js"></script>\n  </head>|' \
        "$portal/index.html" > "$output/devices/$device/files"
    cp "$output/devices/$device/files" "$output/devices/$device/desktop"
done
python3 - "$root/web" "$output" <<'PYTHON'
import sys
from pathlib import Path

web, output = map(Path, sys.argv[1:])
template = (web / 'fleet/wayland.html').read_text().replace('{{viewer}}', (web / 'viewer.html').read_text())
for device, destination, platform, role, description, backend, fallback in [
    ('nix', 'desktop', 'GNOME', '移动电脑', '连接 nix 当前桌面。锁定时，按回车在笔记本的锁屏界面解锁。', 'GNOME Wayland / Mutter / EIS', ''),
    ('echova', 'main-screen.html', 'GNOME', '工作站', '优先连接实体屏，无实体屏时使用 2560 × 1440 虚拟屏。锁定时，按回车在 GNOME 锁屏界面输入密码。', '自动选屏', ''),
    ('lerrem', 'desktop', 'Linux X11', '工作站', '默认连接 lerrem 主屏，多屏时可点击顶栏的「切换屏幕」。', 'X11 / XTest', ''),
    ('jiang-chenx', 'desktop', 'Windows', '工作站', '默认连接 Windows 主屏，多屏时可点击顶栏的「切换屏幕」。', 'Windows / DXGI', ''),
]:
    page = template
    values = dict(host=device, device_id=device, platform=platform, files_base='/',
                  role=role, session_description=description, display_backend=backend, compat_link=fallback)
    for name, value in values.items():
        page = page.replace('{{' + name + '}}', value)
    (output / 'devices' / device / destination).write_text(page)
PYTHON
# 复用发布过的双栏文件客户端，后续桌面或工作台更新也使用相同的复制路径。
file_client=${SCREEN_CONTROL_NEXT_FILE_CLIENT:-"$HOME/.local/share/screen-control-next/file-client"}
if [[ -f "$file_client/index.html" ]]; then
    python3 "$root/deploy/direct-files/apply-client.py" "$file_client" "$output"
fi
