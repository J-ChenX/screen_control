#!/usr/bin/env python3
"""Check one registered file SSH identity from this host; emit a credential-free report."""
import argparse
from datetime import datetime, timezone
import ipaddress
import json
import os
import re
import selectors
import socket
import subprocess
import sys
import time

DEVICES = ("lerrem", "echova", "nix", "jiang-chenx")
TARGET_PATTERN = re.compile(r"([A-Za-z0-9_][A-Za-z0-9_.-]*)@([A-Za-z0-9][A-Za-z0-9.:-]*)")


def destination(device, settings):
    matches = [item.partition("=")[2].strip() for item in settings.split(",")
               if item.partition("=")[0].strip().lower() == device]
    if not matches:
        return None, "unconfigured"
    if len(matches) != 1:
        return None, "config_error"
    match = TARGET_PATTERN.fullmatch(matches[0])
    if not match or match[1].lower() in {"root", "system"}:
        return None, "config_error"
    if ":" in match[2]:
        try:
            ipaddress.IPv6Address(match[2])
        except ValueError:
            return None, "config_error"
    return matches[0], None


def check(target):
    options = (
        "BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
        "PreferredAuthentications=publickey", "NumberOfPasswordPrompts=0",
        "ConnectionAttempts=1", "ConnectTimeout=5", "ControlPath=none",
        "ClearAllForwardings=yes", "ForwardAgent=no", "PermitLocalCommand=no",
        "ProxyJump=none", "ProxyCommand=none", "RemoteCommand=none",
        "ForkAfterAuthentication=no",
    )
    args = ["ssh", "-v", "-N", "-T"]
    for option in options:
        args.extend(["-o", option])
    args.extend(["--", target])
    confirmed = 1  # Valid registration. Later stages require OpenSSH evidence.
    try:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.PIPE, env={**os.environ, "LC_ALL": "C"})
    except OSError:
        return confirmed, "client_error"
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stderr, selectors.EVENT_READ)
            deadline = time.monotonic() + 10
            pending = b""
            while time.monotonic() < deadline:
                if not selector.select(max(0, deadline - time.monotonic())):
                    break
                chunk = os.read(process.stderr.fileno(), 16384)
                if not chunk:
                    return confirmed, "unconfirmed"
                lines = (pending + chunk).split(b"\n")
                pending = lines.pop()[-16384:]
                for line in lines:
                    if b"Connection established." in line:
                        confirmed = 2
                    elif b" is known and matches " in line:
                        confirmed = 3
                    elif line.startswith(b"Authenticated to ") and b'using "publickey"' in line:
                        return 4, "ok"
                    elif b"REMOTE HOST IDENTIFICATION HAS CHANGED" in line:
                        return confirmed, "key_changed"
                    elif b"Host key verification failed" in line:
                        return confirmed, "key_untrusted"
                    elif b"Permission denied (" in line:
                        return 3, "auth_denied"
                    elif b"Connection refused" in line:
                        return confirmed, "refused"
                    elif b"Could not resolve hostname" in line:
                        return confirmed, "resolve_error"
                    elif b"timed out" in line.lower():
                        return confirmed, "timeout"
            return confirmed, "timeout"
    finally:
        process.kill()
        process.wait()
        process.stderr.close()


def make_report(device):
    start = time.monotonic()
    target, error = destination(device, os.environ.get("SCREEN_CONTROL_FILE_SSH_TARGETS", ""))
    confirmed, result = (0, error) if error else check(target)
    return dict(schema="screen-control.ssh-check.v1", source=socket.gethostname(),
                  target=device, checkedAt=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  durationMs=round((time.monotonic() - start) * 1000), confirmed=confirmed, result=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", choices=DEVICES)
    opts = parser.parse_args()
    report = make_report(opts.device)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["result"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
