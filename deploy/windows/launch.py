"""Start the native agent in the signed-in user's interactive session."""
import json
import os
from pathlib import Path
import socket
import subprocess
import time


def wait_for_address(listen, seconds=120):
    # Login can precede the Tailscale interface. Never fall back to a wildcard.
    host = listen.rsplit(":", 1)[0]
    deadline = time.monotonic() + seconds
    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind((host, 0))
            return
        except OSError as error:
            if error.winerror != 10049 or time.monotonic() >= deadline:
                raise
            time.sleep(2)

root = Path(__file__).resolve().parent
settings = json.loads((root / "listen.json").read_text(encoding="utf-8-sig"))
env = dict(os.environ,
           SCREEN_CONTROL_NEXT_BACKEND="windows",
           SCREEN_CONTROL_NEXT_LISTEN=settings["listen"],
           SCREEN_CONTROL_NEXT_FLEET=settings["fleet"],
           SCREEN_CONTROL_NEXT_TTL="300",
           SCREEN_CONTROL_NEXT_PYTHON=str(root / "runtime" / "Scripts" / "python.exe"),
           SCREEN_CONTROL_NEXT_ADMIN_FILE=str(root / "private" / "operator"))
rate_file = root / "default-mbps"
if rate_file.is_file():
    env["SCREEN_CONTROL_NEXT_DEFAULT_MBPS"] = rate_file.read_text(encoding="utf-8-sig").strip()
with (root / "agent.log").open("ab") as log:
    try:
        wait_for_address(settings["listen"])
    except OSError as error:
        log.write(f"Cannot bind the configured Tailscale address (Windows error {error.winerror}).\n".encode())
        raise SystemExit(1)
    status = subprocess.run([root / "screen-control-next.exe"], cwd=root, env=env,
                            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                            creationflags=subprocess.CREATE_NO_WINDOW)
raise SystemExit(status.returncode)
