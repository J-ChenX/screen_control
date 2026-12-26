"""Open the registered Windows user's portal in an isolated, direct Chrome window."""
import argparse
import ctypes
import http.client
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys


TAILNET = ipaddress.ip_network("100.64.0.0/10")


class Unavailable(Exception):
    """A problem the user can fix and retry without changing system settings."""


def status():
    cli = Path(os.environ["ProgramFiles"]) / "Tailscale/tailscale.exe"
    try:
        data = subprocess.check_output(
            [cli, "status", "--json"], timeout=5, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return json.loads(data)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise Unavailable("无法读取本机 Tailscale 状态。请确认客户端已安装并运行。") from exc


def addresses(state, peer_id):
    if state.get("BackendState") != "Running":
        raise Unavailable("本机 Tailscale 未连接。请连接后重试。")
    peers = [p for p in (state.get("Peer") or {}).values() if p.get("ID") == peer_id]
    if not peer_id or len(peers) != 1:
        raise Unavailable("当前网络中找不到已绑定的门户设备。请检查账号，设备重新注册后需重新安装入口。")
    # A last-known Online flag (or ping) is not a test of the HTTP service.
    def ipv4(node):
        for value in node.get("TailscaleIPs") or []:
            if ipaddress.ip_address(value) in TAILNET:
                return value
        raise Unavailable("未找到可用的 Tailscale IPv4 地址。")

    return ipv4(state.get("Self") or {}), ipv4(peers[0])


def check_portal(local, remote, port):
    # Numeric address + HTTPConnection avoids DNS, proxy discovery and redirects.
    conn = http.client.HTTPConnection(remote, port, timeout=5)
    try:
        conn.connect()
        if conn.sock.getsockname()[0] != local:
            raise Unavailable("当前到门户的路由未使用本机 Tailscale 地址。请检查 VPN 或虚拟网卡的分流设置。")
        conn.request("GET", "/", headers={"Connection": "close"})
        response = conn.getresponse()
        if response.status != 200:
            raise Unavailable(f"已连到门户，但首页返回 HTTP {response.status}。请检查服务和访问权限。")
        if b"/fleet.js" not in response.read(65536):
            raise Unavailable("返回的页面不是设备工作台。请核对门户设备和端口。")
    except (OSError, http.client.HTTPException) as exc:
        raise Unavailable(f"无法通过 Tailscale 访问门户的 {port} 端口。请检查目标设备、网络和门户服务。") from exc
    finally:
        conn.close()


def browser_command(remote, port):
    chrome = Path("Google/Chrome/Application/chrome.exe")
    for folder in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if folder in os.environ and (Path(os.environ[folder]) / chrome).is_file():
            executable = Path(os.environ[folder]) / chrome
            break
    else:
        raise Unavailable("找不到 Google Chrome。请检查是否已安装。")
    # Without a separate data directory a running Chrome can consume the URL
    # in the user's regular browser process and ignore the new proxy flags.
    profile = Path(os.environ["LOCALAPPDATA"]) / "ScreenControlNextPortal/Chrome"
    return [
        str(executable), f"--user-data-dir={profile}", "--no-proxy-server",
        "--no-first-run", "--no-default-browser-check", "--disable-extensions",
        "--disable-background-networking", "--disable-sync", f"--app=http://{remote}:{port}/",
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("peer_id")
    parser.add_argument("port", type=int)
    parser.add_argument("--check", action="store_true", help="Check without opening Chrome")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")
    while True:
        try:
            local, remote = addresses(status(), args.peer_id)
            command = browser_command(remote, args.port)
            check_portal(local, remote, args.port)
            if not args.check:
                subprocess.Popen(command)
            return 0
        except (Unavailable, OSError, ValueError) as exc:
            if args.check:
                print(exc, file=sys.stderr)
                return 1
            # pythonw has no console. MB_RETRYCANCEL | MB_ICONWARNING.
            if ctypes.windll.user32.MessageBoxW(None, str(exc), "设备工作台 · Tailscale 直连", 0x35) != 4:
                return 1


if __name__ == "__main__":
    sys.exit(main())
