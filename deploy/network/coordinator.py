"""整五分钟检测。中继、持续丢包和经独立入口确认的 Windows 隧道故障。"""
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


def online_nodes(config, windows_checks=None):
    status = guard.status(config)  # 同时核对协调者稳定身份
    if windows_checks is not None:
        import windows_recovery
        windows_checks.append(windows_recovery.bound(config, status))
    peers = {peer["ID"] for peer in status["Peer"].values() if peer.get("Online") is True}
    agents = guard.api(config, "control/snapshot")["data"]["devices"]
    return {device["id"] for device in agents
            if device.get("state") == "online" and device["id"] in config["nodes"]
            and (device["id"] == config["local"] or config["nodes"][device["id"]]["id"] in peers)}


def measure(config):
    guard.api(config, "health")
    checks = [] if config.get("windowsRecovery") in ("restart", "observe") else None
    online = online_nodes(config, checks)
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
            result = {"startedAt": started, "online": sorted(online & online_nodes(config, checks)), "edges": edges}
            if checks is not None:
                result["windowsBound"] = len(checks) == 2 and all(checks)
            return result
        if result["state"] != "running":
            raise RuntimeError("检测状态异常")
        time.sleep(1)
    raise RuntimeError("检测未按时完成")


def complete_edge(edge):
    return (edge["path"] in REACHABLE and type(edge["attempts"]) is int and edge["attempts"] == 5
            and type(edge["responses"]) is int and 0 < edge["responses"] <= 5)


def timeout_edge(edge):
    return (edge["path"] == "timeout" and type(edge["attempts"]) is int and edge["attempts"] == 5
            and type(edge["responses"]) is int and 0 <= edge["responses"] < 5)


def directions(pair):
    a, b = pair.split("|")
    return a + ">" + b, b + ">" + a


def online_pairs(observation):
    for i, a in enumerate(guard.NAMES):
        for b in guard.NAMES[i + 1:]:
            if a in observation["online"] and b in observation["online"]:
                pair = "|".join(sorted((a, b)))
                yield pair, [observation["edges"][key] for key in directions(pair)]


def relay_pairs(observation):
    for pair, edges in online_pairs(observation):
        if all(complete_edge(e) for e in edges) and any(e["path"] in guard.RELAY for e in edges):
            yield pair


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


# 只用整五分钟调度的样本累计。页面点击、验收和确认轮不会增加计数。
LOSS_ROUNDS = 3
LIGHT_LOSS_ROUNDS = 5
LOSS_COOLDOWN = 3600
LOSS_FAILED_COOLDOWN = 3 * 3600


def loss_pairs(observation):
    """只有双向完整运行、整对收到过响应才计算损失。末次直连也可能丢包。"""
    for pair, edges in online_pairs(observation):
        if all(complete_edge(e) or timeout_edge(e) for e in edges):
            missed = 10 - sum(e["responses"] for e in edges)
            if 0 < missed < 10:
                yield pair, missed


def track_loss(state, observation, now):
    """每对各自连续计数。断档、恢复、离线、缺少探针都会中断连续记录。"""
    old = state.s.get("lossWindow", {})
    stamp = observation["startedAt"]
    if not stamp or stamp in old.get("samples", []):
        return {}
    previous, samples, timeouts = {}, [], {}
    if old:
        age = now - old["time"]
        slots = int(now // 300) - int(old["time"] // 300)
        if slots == 1 and 180 <= age <= 420:
            previous, samples = old["missed"], old["samples"]
            timeouts = old.get("timeouts", {})
    history, consecutive, candidates = {}, {}, {}
    for pair, missed in loss_pairs(observation):
        history[pair] = (previous.get(pair, []) + [missed])[-LIGHT_LOSS_ROUNDS:]
        if any(timeout_edge(observation["edges"][k]) for k in directions(pair)):
            consecutive[pair] = min(LOSS_ROUNDS, timeouts.get(pair, 0) + 1)
        recent = history[pair][-LOSS_ROUNDS:]
        # 三轮均有损失，且至少两轮缺失 2/10 以上，或三轮均有末次超时。
        # 轻微损失观察五轮。所有候选按相同的最近三轮比较，避免偏向长窗口。
        if len(recent) == LOSS_ROUNDS and (sum(n >= 2 for n in recent) >= 2
                or consecutive.get(pair, 0) == LOSS_ROUNDS or len(history[pair]) == LIGHT_LOSS_ROUNDS):
            candidates[pair] = sum(recent)
    state.s["lossWindow"] = {"time": now, "samples": (samples + [stamp])[-LIGHT_LOSS_ROUNDS:],
                             "missed": history, "timeouts": consecutive}
    state.persist()
    return candidates


def schedule(config, state, observation, now):
    if state.s["active"]:
        return "no-change"
    if config.get("windowsRecovery") in ("restart", "observe"):
        import windows_recovery
        outcome = windows_recovery.consider(guard, config, state, observation, now)
        if outcome:
            return outcome
    elif state.s.pop("windowsEvidence", None):
        state.persist()
    pairs = list(relay_pairs(observation))
    candidates = track_loss(state, observation, now)
    if not pairs and not candidates:
        return "no-change"
    if not guard.allowed(state.s["history"], now, guard.GLOBAL_DAY_LIMIT):
        return "cooldown"

    # 原有中继路径优先。丢包必须用新一轮双向探测独立确认，不能拼接两轮的结果。
    scheduled = None
    if not pairs:
        if now < state.s.get("lossNextAt", 0):
            return "loss-backoff"
        scheduled = observation
        start = time.monotonic()
        window = state.s["lossWindow"]
        # 先消费本次确认资格。超时、中断、旧样本均不能遗留一条随时可执行的恢复请求。
        previous, timeouts = window["missed"], window["timeouts"]
        window.update(missed={}, timeouts={})
        state.persist()
        observation = measure(config)
        now += int(time.monotonic() - start)
        if not observation["startedAt"] or observation["startedAt"] in window["samples"]:
            return "loss-unconfirmed"
        fresh = dict(loss_pairs(observation))
        scores = {pair: total + fresh[pair] for pair, total in candidates.items() if pair in fresh}
        # 确认轮若已恢复或没有有效证据，移除旧记录。新出现的故障从下个定时轮开始。
        window["missed"] = {p: v for p, v in previous.items() if p in fresh}
        window["timeouts"] = {p: v for p, v in timeouts.items() if p in fresh}
        state.persist()
        print(json.dumps({"lossCheck": observation["startedAt"], "missed": fresh, "confirmed": scores}))
        if not scores:
            return "loss-unconfirmed"
        pairs = sorted(scores, key=lambda p: (-scores[p], p))

    # 即便只涉及一台 Linux，也要核对全体工作器，不能覆盖未结束或未知的事务。
    checked_at = time.monotonic()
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
            preflight = int(time.monotonic() - checked_at)
            if preflight > 60:
                return "preflight-expired"
            now += preflight
            token = uuid4().hex
            state.s["active"] = {"node": node, "stage": "port", "token": token,
                                 "created": now, "pair": pair, "before": observation}
            if scheduled is not None:
                # 两份基线都要验收，避免确认轮末次超时掩盖原有的局域网直连。
                state.s["active"].update(reason="loss", scheduledBefore=scheduled)
                state.s["lossNextAt"] = now + LOSS_COOLDOWN
            state.s.pop("lossWindow", None)
            state.s.pop("windowsEvidence", None)
            state.s["history"] = [t for t in state.s["history"] if now - t < 86400] + [now]
            state.persist()  # A lost prepare acknowledgement must never replay a port change.
            guard.worker(config, node, "prepare", {"token": token, "stage": "port",
                         "configDigest": worker["configDigest"], "serviceDigest": worker["serviceDigest"]})
            return "port-prepared " + pair + " " + node
    if failed_rescues:
        raise RuntimeError("独立救援通道不可用：" + ", ".join(sorted(failed_rescues)))
    return "worker-cooldown"


def finish(state, outcome):
    active = state.s["active"]
    if active.get("reason") == "loss" and outcome != "committed":
        state.s["lossNextAt"] = active["created"] + LOSS_FAILED_COOLDOWN
    state.s["last"] = {**active, "result": outcome}
    state.s["active"] = None
    state.persist()
    return outcome


def verify(config, state, now):
    # This timer only follows an existing transaction; it never creates a recovery attempt.
    active = state.s["active"]
    if not active:
        return "idle"
    if active.get("stage") == "windows-restart":
        import windows_recovery
        return windows_recovery.verify(guard, config, state, now, finish)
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
    loss = active.get("reason") == "loss"
    pair = active["pair"]
    missed = sum(5 - observation["edges"][key]["responses"] for key in directions(pair))
    good = guard.retained(active["before"], observation, pair)
    if loss:
        good = good and guard.retained(active["scheduledBefore"], observation, pair) and missed <= 1
    if not good:
        # 仅记录路径变化和响应数。保留 guard.retained 的完整验收规则。
        before = active["before"]
        changes = {key: [before["edges"][key]["path"], edge["path"], edge["responses"]]
                   for key, edge in observation["edges"].items()
                   if edge["path"] != before["edges"][key]["path"] or not guard.confirmed(edge, guard.DIRECT)}
        print(json.dumps({"sample": observation["startedAt"], "pair": pair, "paths": changes, "missed": missed,
                          "lost": sorted(set(before["online"]) - set(observation["online"]))}))
        return "verification-incomplete"
    # 丢包恢复的两轮共 20 次探测，最多允许 1 次未响应。连续 4/5 不能当作恢复。
    if (previous and 45 <= now - previous["time"] <= 150 and observation["startedAt"] != previous["sample"]
            and (not loss or previous["missed"] + missed <= 1)):
        check_rescue(config, node)
        guard.worker(config, node, "commit", token=token)
        return "commit-requested"
    active["verified"] = {"sample": observation["startedAt"], "time": now, "missed": missed}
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
    config.update(portal=origin, origin=origin,
                  windowsRecovery=os.environ.get("SCREEN_CONTROL_NEXT_WINDOWS_RECOVERY", "off"))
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
            if "windowsBound" in observation:
                report["windowsMode"] = config["windowsRecovery"]
            if "windowsCheck" in observation:
                report["windowsCheck"] = observation["windowsCheck"]
            report["relays"] = list(relay_pairs(observation))
            report["missed"] = dict(loss_pairs(observation))
            report["lossWindow"] = state.s.get("lossWindow", {}).get("missed", {})
            report["timeoutStreaks"] = state.s.get("lossWindow", {}).get("timeouts", {})
            if state.s.get("lossNextAt", 0) > time.time():
                report["lossNextAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(state.s["lossNextAt"]))
            if state.s["active"]:
                report["trigger"] = state.s["active"].get("reason", "relay")
            report["incomplete"] = {key: [edge["path"], edge["responses"], edge["attempts"]]
                                    for key, edge in observation["edges"].items() if not complete_edge(edge)}
            report["offline"] = sorted(set(guard.NAMES) - set(observation["online"]))
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
