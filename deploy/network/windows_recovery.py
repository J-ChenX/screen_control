"""Bounded recovery for the Windows ↔ portal tunnel, under the existing coordinator lock."""

from datetime import datetime
import json
import re
import subprocess
import time
from uuid import uuid4

WINDOWS = "jiang-chenx"
PORTAL = "lerrem"
PAIR = WINDOWS + "|" + PORTAL
COOLDOWN = 12 * 3600
POWERSHELL = (r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive '
              r'-File "C:\Program Files\ScreenControlNext\NetworkRecovery\windows-recovery.ps1"')
CHECK_ERRORS = (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired)


def bound(config, status):
    """A missing Mesh agent is expected here. Require exact Tailscale identities instead."""
    via = config.get("windowsVia")
    if (via not in ("nix", "echova") or config.get("local") != PORTAL
            or config.get("coordinator") != PORTAL or status.get("BackendState") != "Running"):
        return False
    for name in (PORTAL, WINDOWS, via):
        node = config["nodes"][name]
        peers = [status["Self"]] if name == PORTAL else list(status["Peer"].values())
        matches = [p for p in peers if p.get("ID") == node["id"] or node["ip"] in (p.get("TailscaleIPs") or [])]
        if len(matches) != 1:
            return False
        peer = matches[0]
        if (peer.get("ID") != node["id"] or node["ip"] not in (peer.get("TailscaleIPs") or [])
                or peer.get("Online") is not True or peer.get("Expired")):
            return False
    return True


def edge_is(edge, paths, attempts, responses):
    return (edge["path"] in paths and type(edge["attempts"]) is int and edge["attempts"] == attempts
            and type(edge["responses"]) is int and edge["responses"] == responses)


def evidence(guard, config, observation):
    via = config.get("windowsVia")
    if (via not in ("nix", "echova") or observation.get("windowsBound") is not True
            or not {PORTAL, via}.issubset(observation["online"])):
        return "unbound"
    edges = observation["edges"]

    def good(source, target):
        return edge_is(edges[source + ">" + target], (*guard.DIRECT, *guard.RELAY), 5, 5)

    if good(PORTAL, WINDOWS) and good(WINDOWS, PORTAL) and WINDOWS in observation["online"]:
        return "healthy"
    if not (good(PORTAL, via) and good(via, PORTAL) and good(via, WINDOWS)):
        return "no-witness"
    if not edge_is(edges[PORTAL + ">" + WINDOWS], ("timeout",), 5, 0):
        return "other"
    # If the portal cannot reach Windows by SSH, *all* Windows-sourced probes are missing.
    missing = all(edge_is(edges[WINDOWS + ">" + n], ("unavailable",), 0, 0) for n in guard.LINUX)
    silent = edge_is(edges[WINDOWS + ">" + PORTAL], ("timeout",), 5, 0) and good(WINDOWS, via)
    return "candidate" if missing or silent else "other"


def ping(ip, tsmp):
    """Unknown CLI errors, subprocess timeouts and partial replies never count as silence."""
    command = ["tailscale", "ping", "--c=1", "--timeout=5s"]
    if tsmp:
        command.append("--tsmp")
    proc = subprocess.run([*command, ip], capture_output=True, timeout=8, text=True, check=False)
    output = proc.stdout.strip()
    if proc.returncode == 0 and re.fullmatch(r"pong from .+ \(" + re.escape(ip) + r"(, \d+)?\) via .+ in .+", output):
        return "ok"
    if (proc.returncode == 1 and output == f'ping "{ip}" timed out'
            and proc.stderr.strip() in ("", "no reply")):
        return "timeout"
    return "unknown"


def remote(guard, config, active=None):
    """The installed guard pins the SSH key, host keys, and the registered jump host."""
    node = config["nodes"][WINDOWS]
    if (config.get("windowsVia") not in ("nix", "echova") or config.get("local") != PORTAL
            or config.get("coordinator") != PORTAL):
        raise ValueError("Windows 维护入口未登记")
    if active is None:
        cmd = POWERSHELL + " -Action Probe"
    else:
        # Only a newly reserved, time-limited action can reach this path. No free-form arguments.
        if (config.get("windowsRecovery") != "restart" or active.get("stage") != "windows-restart"
                or active["node"] != WINDOWS or active["pair"] != PAIR
                or not re.fullmatch("[0-9a-f]{32}", active["token"])):
            raise ValueError("未启用 Windows 恢复或事务不符")
        cmd = (POWERSHELL + " -Action Request -Token " + active["token"]
               + " -ExpectedPid %d -ExpectedStart %d -Until %d"
               % (active["servicePid"], active["serviceStart"], active["created"] + 90))
    response = json.loads(guard.run(guard.ssh(config, node["ssh"], cmd), timeout=35))
    if not isinstance(response, dict) or type(response.get("version")) is not int or response["version"] != 1:
        raise ValueError("Windows 工作器版本不符")
    if active is not None:
        if response.get("queued") != active["token"]:
            raise ValueError("Windows 事务回执不符")
        return response
    expected = [config["nodes"][n]["id"] for n in (WINDOWS, PORTAL, config["windowsVia"])]
    if (response.get("nodes") != expected or response.get("route") is not True
            or any(type(response.get(k)) is not int or response[k] <= 0 for k in ("servicePid", "serviceStart"))):
        raise ValueError("Windows 工作器身份或服务实例不符")
    return response


def inspect_pair(guard, config, expected, observation=None):
    def skip(reason):
        if observation is not None:
            observation["windowsCheck"] = reason

    if not bound(config, guard.status(config)):
        return skip("identity-changed")
    ip = config["nodes"][WINDOWS]["ip"]
    if ping(ip, False) != "ok":
        return skip("no-disco")
    if ping(ip, True) != ("timeout" if expected == "stalled" else "ok"):
        return skip("tsmp-unconfirmed")
    probe = remote(guard, config)
    guard.api(config, "health")
    if not bound(config, guard.status(config)):
        return skip("identity-changed")
    if probe.get("result") != expected:
        reason = probe.get("result")
        return skip(reason if reason in ("recent", "busy", "cooldown", "healthy", "web-reachable") else "unconfirmed")
    return probe


def sample_time(stamp, now):
    if not isinstance(stamp, str):
        raise ValueError("无有效采样时间")
    value = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if value.tzinfo is None or not -5 <= now - value.timestamp() <= 150:
        raise ValueError("采样过期")
    return value.timestamp()


def consider(guard, config, state, observation, now):
    """Return None for ordinary Linux recovery. Consume old evidence before any network I/O."""
    data = state.s
    mode = config["windowsRecovery"]
    previous = data.pop("windowsEvidence", None)
    if previous:
        state.persist()
    condition = evidence(guard, config, observation)
    observation["windowsCheck"] = condition
    if condition == "healthy" and data.get("windowsDisarmed"):
        try:
            sample_time(observation["startedAt"], now)
            if inspect_pair(guard, config, "healthy"):
                data.pop("windowsDisarmed")
                state.persist()
                observation["windowsCheck"] = "rearmed"
        except CHECK_ERRORS:
            observation["windowsCheck"] = "rearm-unconfirmed"
        return None
    if condition != "candidate":
        return None
    if data.get("windowsDisarmed") or now < data.get("windowsNextAt", 0):
        observation["windowsCheck"] = "disarmed" if data.get("windowsDisarmed") else "cooldown"
        return None
    start = time.monotonic()
    try:
        stamp = sample_time(observation["startedAt"], now)
        if previous and stamp <= previous["stamp"]:
            observation["windowsCheck"] = "duplicate"
            return None
        result = inspect_pair(guard, config, "stalled", observation)
    except CHECK_ERRORS:
        observation["windowsCheck"] = "probe-unavailable"
        return None
    if not result:
        return None
    pid, started = result["servicePid"], result["serviceStart"]
    if now - started < 600:
        observation["windowsCheck"] = "recent-service"
        return None
    current = {"stamp": stamp, "servicePid": pid, "serviceStart": started,
               "via": config["windowsVia"], "mode": mode}
    consecutive = (previous and int(stamp // 300) - int(previous["stamp"] // 300) == 1
                   and 180 <= stamp - previous["stamp"] <= 420
                   and all(previous.get(k) == v for k, v in current.items() if k != "stamp"))
    if not consecutive or mode != "restart":
        data["windowsEvidence"] = current
        state.persist()
        observation["windowsCheck"] = "would-restart" if consecutive else "first-confirmed"
        return "windows-observing" if mode == "restart" else None
    if not guard.allowed(data["history"], now, guard.GLOBAL_DAY_LIMIT):
        return "windows-global-cooldown"
    for node in guard.LINUX:
        worker = guard.worker(config, node, "inspect")
        if worker.get("blocked") is not False or worker["pending"] is not None:
            return "windows-maintenance-busy"
    if not bound(config, guard.status(config)):
        return "windows-identity-changed"
    guard.api(config, "health")
    elapsed = time.monotonic() - start
    if not 0 <= elapsed <= 60:
        return "windows-preflight-expired"
    created = int(now + elapsed)
    observation["windowsCheck"] = "second-confirmed"
    active = {"stage": "windows-restart", "node": WINDOWS, "pair": PAIR, "reason": "tunnel",
              "created": created, "token": uuid4().hex, "servicePid": pid, "serviceStart": started}
    data["active"] = active
    data["windowsDisarmed"] = True
    data["windowsNextAt"] = created + COOLDOWN
    data["history"] = [t for t in data["history"] if created - t < 86400] + [created]
    data.pop("lossWindow", None)
    state.persist()  # Losing the SSH response cannot authorize a second service restart.
    try:
        remote(guard, config, active)
    except CHECK_ERRORS:
        return "windows-ack-unknown"
    return "windows-restart-requested"


def verify(guard, config, state, now, finish):
    """The minute timer never sends a request. No ports/configuration to roll back."""
    active = state.s["active"]
    age = now - active["created"]
    if not 0 <= age < guard.LEASE:
        return finish(state, "windows-unverified")
    if age < 60:
        return "windows-settling"
    previous = active.pop("verified", None)
    state.persist()
    try:
        result = inspect_pair(guard, config, "healthy")
    except CHECK_ERRORS:
        return "windows-verification-unavailable"
    if (not result or result.get("lastToken") != active["token"] or result.get("lastResult") != "started"
            or result["serviceStart"] <= active["serviceStart"] or result["servicePid"] == active["servicePid"]):
        return "windows-verification-incomplete"
    if (previous and 45 <= now - previous["time"] <= 150
            and previous["serviceStart"] == result["serviceStart"] and previous["servicePid"] == result["servicePid"]):
        state.s.pop("windowsDisarmed", None)
        return finish(state, "windows-recovered")
    active["verified"] = {"time": now, "serviceStart": result["serviceStart"], "servicePid": result["servicePid"]}
    state.persist()
    return "windows-verifying"
