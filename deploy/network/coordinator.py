"""Scheduled four-device path checks. Only confirmed relay pairs can request a port transaction."""
import argparse
import fcntl
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.error import HTTPError
from uuid import uuid4

# Use the same identity registry, locks, history, worker protocol and rollback leases as the installed guard.
guard_spec = importlib.util.spec_from_file_location("network_guard", "/usr/local/lib/screen-control-network-guard/recovery.py")
guard = importlib.util.module_from_spec(guard_spec)
guard_spec.loader.exec_module(guard)


# 8445 并行探测，整轮最多 90 秒。既有 guard.sample 的固定 22 秒不足以覆盖慢中继。
ROUND_TIMEOUT = 95
REACHABLE = (*guard.DIRECT, *guard.RELAY)


def online_nodes(config):
    status = guard.status(config)  # 同时核对协调者稳定身份
    peers = {peer["ID"] for peer in status["Peer"].values() if peer.get("Online") is True}
    agents = guard.api(config, "control/snapshot")["data"]["devices"]
    return {device["id"] for device in agents
            if device.get("state") == "online" and device["id"] in config["nodes"]
            and (device["id"] == config["local"] or config["nodes"][device["id"]]["id"] in peers)}


def measure(config):
    guard.api(config, "health")
    online = online_nodes(config)
    try:
        started = guard.api(config, "network/tests", True)["data"]["startedAt"]
    except HTTPError as error:
        if error.code != 429:
            raise
        # 页面刚手动测试过，等待一次限流窗口，绝不复用上轮结果。
        time.sleep(15)
        started = guard.api(config, "network/tests", True)["data"]["startedAt"]
    deadline = time.monotonic() + ROUND_TIMEOUT
    while time.monotonic() < deadline:
        result = guard.api(config, "network/tests")["data"]
        if not started or result["startedAt"] != started:
            raise RuntimeError("检测轮次被替换")
        if result["state"] == "complete":
            edges = {}
            for edge in result["results"]:
                a, b = edge["source"], edge["target"]
                key = a + ">" + b
                if a not in guard.NAMES or b not in guard.NAMES or a == b or key in edges:
                    raise ValueError("检测结果登记集合无效")
                edges[key] = edge
            if len(edges) != len(guard.NAMES) * (len(guard.NAMES) - 1):
                raise ValueError("检测结果不完整")
            # 慢链路上请求可能持续数十秒。仅允许首尾均在线的设备参与变更。
            return {"startedAt": started, "online": sorted(online & online_nodes(config)), "edges": edges}
        if result["state"] != "running":
            raise RuntimeError("检测状态异常")
        time.sleep(1)
    raise RuntimeError("检测未按时完成")


def complete_edge(edge):
    return (edge["path"] in REACHABLE and edge["attempts"] == 5
            and type(edge["responses"]) is int and 0 < edge["responses"] <= 5)


def relay_pairs(observation):
    for i, a in enumerate(guard.NAMES):
        for b in guard.NAMES[i + 1:]:
            if a not in observation["online"] or b not in observation["online"]:
                continue
            edges = [observation["edges"][key] for key in (a + ">" + b, b + ">" + a)]
            if (all(complete_edge(e) for e in edges)
                    and any(e["path"] in guard.RELAY for e in edges)):
                yield "|".join(sorted((a, b)))


def check_rescue(config, node):
    if node == "nix" and os.environ.get("SCREEN_CONTROL_NEXT_NIX_LAN"):
        address = str(ipaddress.IPv4Address(os.environ["SCREEN_CONTROL_NEXT_NIX_LAN"]))
        source_ip = str(ipaddress.IPv4Address(os.environ["SCREEN_CONTROL_NEXT_COORDINATOR_LAN"]))
        user = config["nodes"][node]["ssh"].split("@", 1)[0]
        # The laptop also has a native SSH route on the coordinator's LAN.
        # SSH_CONNECTION must confirm the expected LAN endpoints, independently of tailscaled.
        command = ["ssh", "-F", "/dev/null", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                   "-o", "HostKeyAlias=" + config["nodes"][node]["ip"],
                   "-o", "UserKnownHostsFile=" + config["knownHosts"], "-o", "ConnectTimeout=5",
                   f"{user}@{address}", 'hostname && printenv SSH_CONNECTION']
        try:
            host, connection = guard.run(command, timeout=10).decode().splitlines()
            source, _, target, port = connection.split()
            if (host, source, target, port) == (config["rescue"][node]["hostname"], source_ip, address, "22"):
                return
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
            pass
    guard.rescue(config, node)


def schedule(config, state, observation, now):
    pairs = list(relay_pairs(observation))
    if not pairs or state.s["active"]:
        return "no-change"
    if not guard.allowed(state.s["history"], now, guard.GLOBAL_DAY_LIMIT):
        return "cooldown"
    workers = {node: guard.worker(config, node, "inspect") for node in guard.LINUX}
    if any(w["blocked"] or w["pending"] for w in workers.values()):
        raise RuntimeError("已有工作器事务或阻断，保留现状")
    failed_rescues = set()
    for pair in pairs:
        eligible = [n for n in guard.LINUX if n in pair.split("|")]
        last = state.s.get("last", {})
        if last.get("pair") == pair and last.get("result") != "committed" and last.get("node") in eligible:
            eligible.append(eligible.pop(eligible.index(last["node"])))
        for node in eligible:
            worker = workers[node]
            if not guard.allowed(worker["history"], now):
                continue
            if node in failed_rescues:
                continue
            try:
                check_rescue(config, node)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                failed_rescues.add(node)
                continue
            token = uuid4().hex
            state.s["active"] = {"node": node, "stage": "port", "token": token,
                                 "created": now, "pair": pair, "before": observation}
            state.s["history"] = [t for t in state.s["history"] if now - t < 86400] + [now]
            state.persist()  # A lost prepare acknowledgement must never replay a port change.
            guard.worker(config, node, "prepare", {"token": token, "stage": "port",
                         "configDigest": worker["configDigest"], "serviceDigest": worker["serviceDigest"]})
            return "port-prepared " + pair + " " + node
    if failed_rescues:
        raise RuntimeError("独立救援通道不可用：" + ", ".join(sorted(failed_rescues)))
    return "worker-cooldown"


def finish(state, outcome):
    state.s["last"] = {**state.s["active"], "result": outcome}
    state.s["active"] = None
    state.persist()
    return outcome


def verify(config, state, now):
    # This timer only follows an existing transaction; it never creates a recovery attempt.
    active = state.s["active"]
    if not active:
        return "idle"
    node, token = active["node"], active["token"]
    workers = {n: guard.worker(config, n, "inspect") for n in guard.LINUX}
    if any(w["blocked"] or (n != node and w["pending"]) for n, w in workers.items()):
        raise RuntimeError("工作器阻断或存在额外事务")
    worker = workers[node]
    if not worker["pending"]:
        last = worker.get("last", {})
        if last.get("token") == token:
            outcome = last["result"]
        elif now > active["created"] + guard.LEASE + 120:
            outcome = "prepare-unknown-expired"
        else:
            return "prepare-unknown"
        return finish(state, outcome)
    if worker["pending"]["token"] != token:
        raise RuntimeError("事务身份不匹配")
    age = now - active["created"]
    if age < 0 or age >= guard.LEASE:
        try:
            guard.worker(config, node, "rollback", token=token)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            # watchdog 可能在 inspect 与 rollback 之间已完成同一事务。只重新读取，不重放。
            current = guard.worker(config, node, "inspect")
            last = current.get("last") or {}
            if (current["blocked"] or current["pending"] or last.get("token") != token
                    or last.get("result") != "rolled-back" or not last.get("before")
                    or current["configDigest"] != last["before"]):
                raise
            return finish(state, "rolled-back")
        return "rollback-requested"
    if age < 150 or worker["pending"]["phase"] != "applied":
        return "settling"
    previous = active.pop("verified", None)
    state.persist()
    observation = measure(config)
    if not guard.retained(active["before"], observation, active["pair"]):
        # 仅记录路径变化和响应数。保留 guard.retained 的完整验收规则。
        before = active["before"]
        changes = {key: [before["edges"][key]["path"], edge["path"], edge["responses"]]
                   for key, edge in observation["edges"].items()
                   if edge["path"] != before["edges"][key]["path"] or not guard.confirmed(edge, guard.DIRECT)}
        print(json.dumps({"sample": observation["startedAt"], "pair": active["pair"], "paths": changes,
                          "lost": sorted(set(before["online"]) - set(observation["online"]))}))
        return "verification-incomplete"
    if previous and 45 <= now - previous["time"] <= 150 and observation["startedAt"] != previous["sample"]:
        check_rescue(config, node)
        guard.worker(config, node, "commit", token=token)
        return "commit-requested"
    active["verified"] = {"sample": observation["startedAt"], "time": now}
    state.persist()
    return "verifying"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["schedule", "verify"])
    mode = parser.parse_args().mode
    config = guard.config()
    if config["local"] != config["coordinator"]:
        raise RuntimeError("仅限登记协调者")
    origin = os.environ["SCREEN_CONTROL_NEXT_NETWORK_ORIGIN"].rstrip("/")
    config.update(portal=origin, origin=origin)
    directory = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "screen-control/network-recovery"
    # Update the actual 8445 result before checking any maintenance state.
    observation = measure(config) if mode == "schedule" else None
    measured_at = time.monotonic()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if observation and time.monotonic() - measured_at > 60:
            raise RuntimeError("检测结果已过期，等待下一轮")
        state = guard.Coordinator(config, directory)
        if mode == "verify":
            outcome = verify(config, state, time.time())
        else:
            outcome = schedule(config, state, observation, time.time())
    if outcome != "idle":
        report = {"outcome": outcome, "sample": observation and observation["startedAt"]}
        if observation:
            report["relays"] = list(relay_pairs(observation))
            report["incomplete"] = {key: [edge["path"], edge["responses"], edge["attempts"]]
                                    for key, edge in observation["edges"].items() if not complete_edge(edge)}
            report["offline"] = sorted(set(guard.NAMES) - set(observation["online"]))
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
