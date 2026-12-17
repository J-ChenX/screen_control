#!/usr/bin/env python3
"""Inspect the Git index for private deployment data. Never print matched values."""
import ast
import ipaddress
from pathlib import PurePosixPath
import re
import subprocess
import sys

EXAMPLE = ipaddress.ip_network("100.64.0.0/23")
TAILNET = ipaddress.ip_network("100.64.0.0/10")
IP = re.compile(r"(?<![\d.])100(?:\.\d{1,3}){3}(?!\d)")
PRIVATE_DNS = re.compile(r"\b(?!example\.ts\.net\b|your-tailnet\.ts\.net\b)[a-z0-9-]+\.ts\.net\b", re.I)
PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")
BLOCKED = re.compile(
    r"(^|/)(?:\.private|\.ssh|\.longtask|node_modules|target|dist|__pycache__|secrets)(/|$)"
    r"|(^|/)(?:operator|[^/]+-operator|peers\.conf|credentials\.json|known_hosts|id_(?:rsa|ed25519)[^/]*)$"
    r"|\.(?:pyc|pem|key|p12|pfx|har|pcap|log|sqlite|db)$|^lab/[^/]*result[^/]*\.json$"
    r"|(^|/)ssh-report[^/]*\.json$", re.I
)


def findings(name, data):
    base = PurePosixPath(name).name.lower()
    if BLOCKED.search(name) or (re.search(r"\.env(?:\.|$)", base) and not base.endswith(".env.example")):
        yield "private or generated path"
    if b"\0" in data:
        return
    text = data.decode("utf-8")
    if name.endswith(".py"):
        ast.parse(text, filename=name)
    for number, line in enumerate(text.splitlines(), 1):
        if PRIVATE_KEY.search(line) or PRIVATE_DNS.search(line):
            yield f"line {number} contains a key header or private DNS name"
        for raw in IP.findall(line):
            try:
                address = ipaddress.ip_address(raw)
            except ValueError:
                continue
            # Outside the documentation/test subnets, never include a literal node address.
            if address in TAILNET and address not in EXAMPLE:
                yield f"line {number} contains a non-example Tailscale address"


def main():
    entries = subprocess.check_output(["git", "ls-files", "-z", "--stage"]).split(b"\0")
    names = []
    objects = []
    for entry in filter(None, entries):
        meta, path = entry.split(b"\t", 1)
        mode, oid, stage = meta.split()
        if stage != b"0" or mode not in (b"100644", b"100755"):
            raise SystemExit(f"Unresolved entry or unsupported file type: {path!r}")
        names.append(path.decode("utf-8"))
        objects.append(oid)
    if not names:
        raise SystemExit("No staged files to check")
    blobs = subprocess.check_output(["git", "cat-file", "--batch"], input=b"\n".join(objects) + b"\n")
    offset = 0
    failed = False
    for name, oid in zip(names, objects):
        header = blobs.index(b"\n", offset)
        actual, kind, size = blobs[offset:header].split()
        if actual != oid or kind != b"blob":
            raise SystemExit("Invalid Git object")
        offset = header + 1
        for issue in findings(name, blobs[offset:offset + int(size)]):
            print(f"{name}: {issue}", file=sys.stderr)
            failed = True
        offset += int(size) + 1
    if not failed:
        print(f"Checked {len(names)} tracked files for deployment data")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
