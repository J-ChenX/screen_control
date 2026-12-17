"""Start the native agent in the signed-in user's interactive session."""
import json
import os
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parent
settings = json.loads((root / "listen.json").read_text(encoding="utf-8-sig"))
env = dict(os.environ,
           SCREEN_CONTROL_NEXT_BACKEND="windows",
           SCREEN_CONTROL_NEXT_LISTEN=settings["listen"],
           SCREEN_CONTROL_NEXT_FLEET=settings["fleet"],
           SCREEN_CONTROL_NEXT_TTL="300",
           SCREEN_CONTROL_NEXT_PYTHON=str(root / "runtime" / "Scripts" / "python.exe"),
           SCREEN_CONTROL_NEXT_ADMIN_FILE=str(root / "private" / "operator"))
with (root / "agent.log").open("ab") as log:
    status = subprocess.run([root / "screen-control-next.exe"], cwd=root, env=env,
                            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                            creationflags=subprocess.CREATE_NO_WINDOW)
raise SystemExit(status.returncode)
