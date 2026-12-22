"""Synthetic replay of the Windows/portal outage. No SSH, service or network access."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy/network"))
import coordinator as network
import windows_recovery as recovery

WIN, SERVER = recovery.WINDOWS, recovery.PORTAL
VIA = "nix"
BASE = 1_800_000_000


def outage(when=BASE, missing=True):
    nodes = network.guard.NAMES
    edges = {a + ">" + b: dict(path="internet", responses=5, attempts=5)
             for a in nodes for b in nodes if a != b}
    edges[SERVER + ">" + WIN].update(path="timeout", responses=0)
    if missing:
        for node in network.guard.LINUX:
            edges[WIN + ">" + node].update(path="unavailable", attempts=0, responses=0)
    else:
        edges[WIN + ">" + SERVER].update(path="timeout", responses=0)
    return {"online": list(network.guard.LINUX), "windowsBound": True, "edges": edges,
            "startedAt": datetime.fromtimestamp(when, timezone.utc).isoformat().replace("+00:00", "Z")}


def healthy(when):
    obs = outage(when, False)
    obs["online"].append(WIN)
    for node in (SERVER + ">" + WIN, WIN + ">" + SERVER):
        obs["edges"][node].update(path="internet", responses=5)
    return obs


class WindowsTunnel(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = network.guard.Coordinator({}, Path(temp.name))
        self.cfg = {"coordinator": SERVER, "local": SERVER, "windowsVia": VIA, "windowsRecovery": "restart",
                    "nodes": {n: {"id": "id" + str(i), "ip": "100.64.0." + str(i), "ssh": "user@fixture"}
                              for i, n in enumerate(network.guard.NAMES, 1)}}
        nodes = self.cfg["nodes"]

        def identity(n):
            return dict(ID=nodes[n]["id"], TailscaleIPs=[nodes[n]["ip"]], Online=True)

        self.status = {"BackendState": "Running", "Self": identity(SERVER),
                       "Peer": {n: identity(n) for n in nodes if n != SERVER}}
        self.probe = {"servicePid": 40, "serviceStart": BASE - 7200, "result": "stalled", "version": 1,
                      "nodes": [nodes[n]["id"] for n in (WIN, SERVER, VIA)], "route": True}
        self.requests = []
        self.worker = self.stub(network.guard, "worker", return_value={"blocked": False, "pending": None})
        self.stub(network.guard, "status", return_value=self.status)
        self.stub(network.guard, "api", return_value={})
        self.stub(network.guard, "ssh", create=True, side_effect=lambda c, dst, command: [dst, command])
        self.transport = self.stub(network.guard, "run", side_effect=self.send)
        self.ping = self.stub(recovery, "ping", side_effect=lambda ip, tsmp: "timeout" if tsmp else "ok")
        self.stub(network, "check_rescue", side_effect=AssertionError("No Linux preparation expected"))

    def stub(self, target, name, **kwargs):
        stub = patch.object(target, name, **kwargs)
        self.addCleanup(stub.stop)
        return stub.start()

    def send(self, command, timeout):
        self.assertEqual(command[0], "user@fixture")
        self.assertIn("windows-recovery.ps1", command[1])
        if "-Action Probe" in command[1]:
            return json.dumps(self.probe).encode()
        self.assertIn("-Action Request", command[1])
        active = self.state.s["active"]
        self.assertTrue(self.state.s["windowsDisarmed"])
        self.assertEqual(len(self.state.s["history"]), 1)
        self.assertIn("-ExpectedPid 40 ", command[1])
        self.assertIn("-Token " + active["token"], command[1])
        self.assertIn("-Until " + str(active["created"] + 90), command[1])
        self.requests.append(active["token"])
        return json.dumps({"version": 1, "queued": active["token"]}).encode()

    def tick(self, index, sample=None, offset=0):
        when = BASE + index * 300
        return network.schedule(self.cfg, self.state, sample or outage(when), when + offset)

    def prepare(self):
        self.assertEqual(self.tick(0), "windows-observing")
        self.worker.assert_not_called()
        self.assertEqual(self.tick(1), "windows-restart-requested")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.state.s["active"]["stage"], "windows-restart")
        self.assertEqual([call.args[1:] for call in self.worker.call_args_list],
                         [(n, "inspect") for n in network.guard.LINUX])

    def recovered(self):
        self.ping.side_effect = None
        self.ping.return_value = "ok"
        self.probe.update(servicePid=80, serviceStart=BASE + 315, result="healthy",
                          lastToken=self.requests[-1], lastResult="started")

    def verify(self, age):
        return network.verify(self.cfg, self.state, BASE + 300 + age)

    def test_original_missing_source_offline_agent_recovers_and_verifies(self):
        self.prepare()
        self.assertEqual(self.tick(2), "no-change")
        self.recovered()
        self.assertEqual(self.verify(40), "windows-settling")
        self.assertEqual(self.verify(80), "windows-verifying")
        self.assertEqual(self.verify(140), "windows-recovered")
        self.assertIsNone(self.state.s["active"])
        self.assertNotIn("windowsDisarmed", self.state.s)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.tick(3), "no-change")
        self.assertEqual(self.tick(4), "no-change")

    def test_full_double_timeout_counts_but_not_partial_results(self):
        self.assertEqual(self.tick(0, outage(BASE, False)), "windows-observing")
        self.assertEqual(self.tick(1, outage(BASE + 300, False)), "windows-restart-requested")

    def test_non_candidates_never_open_maintenance_connection(self):
        for direction, change in [
            (SERVER + ">" + WIN, {"path": "offline"}), (SERVER + ">" + WIN, {"responses": 1}),
            (SERVER + ">" + WIN, {"attempts": 4}), (SERVER + ">" + WIN, {"responses": False}),
            (WIN + ">" + SERVER, {"attempts": 5}), (WIN + ">" + VIA, {"path": "internet"}),
            (VIA + ">" + WIN, {"responses": 4}), (VIA + ">" + SERVER, {"responses": 0}),
            (SERVER + ">" + VIA, {"path": "unavailable"})]:
            sample = outage()
            sample["edges"][direction].update(change)
            self.assertEqual(self.tick(0, sample), "no-change", change)
        for key, value in (("windowsBound", False), ("online", [SERVER]), ("startedAt", "stale")):
            sample = outage()
            sample[key] = value
            self.assertEqual(self.tick(0, sample), "no-change")
        self.assertEqual(self.tick(0, healthy(BASE)), "no-change")
        self.transport.assert_not_called()
        self.worker.assert_not_called()

    def test_disabled_and_observe_never_dispatch(self):
        for mode in ("off", "typo", "observe"):
            self.cfg["windowsRecovery"] = mode
            self.tick(0)
            self.tick(1)
        self.worker.assert_not_called()
        self.cfg["windowsRecovery"] = "restart"
        self.assertEqual(self.tick(2), "windows-observing")
        self.assertFalse(self.requests)

    def test_node_and_witness_binding_fail_closed(self):
        self.assertTrue(recovery.bound(self.cfg, self.status))
        with patch.dict(self.cfg, windowsVia=SERVER):
            self.assertEqual(self.tick(0), "no-change")
        for peer in [self.status["Self"], self.status["Peer"][VIA], self.status["Peer"][WIN]]:
            for key, bad in (("ID", "foreign"), ("Online", False), ("TailscaleIPs", []), ("Expired", True)):
                with patch.dict(peer, {key: bad}):
                    self.assertEqual(self.tick(0), "no-change")
        self.transport.assert_not_called()

    def test_cli_failure_and_healthy_tunnel_are_not_outages(self):
        for replies in [["unknown"], ["timeout"], ["ok", "ok"], ["ok", "unknown"], [TimeoutError()]]:
            self.ping.side_effect = replies
            self.assertEqual(self.tick(0), "no-change")
        self.transport.assert_not_called()

    def test_busy_recent_untrusted_or_stale_worker_breaks_streak(self):
        for key, val in (("result", "busy"), ("result", "recent"), ("result", "healthy"),
                         ("result", "cooldown"), ("nodes", ["unknown"]), ("route", False),
                         ("serviceStart", BASE - 1), ("servicePid", True), ("version", 0)):
            self.assertEqual(self.tick(0), "windows-observing")
            with patch.dict(self.probe, {key: val}):
                self.assertEqual(self.tick(1), "no-change")
            self.assertNotIn("windowsEvidence", self.state.s)
        self.assertFalse(self.requests)
        self.worker.assert_not_called()

    def test_gap_recovery_duplicate_and_changed_service_break_continuity(self):
        self.tick(0)
        self.tick(0)
        self.tick(1)
        self.tick(3)
        self.tick(4, healthy(BASE + 1200))
        self.tick(5)
        self.probe["servicePid"] = 41
        self.tick(6)
        self.tick(7, offset=151)
        self.tick(8)
        self.worker.assert_not_called()
        self.assertFalse(self.requests)

    def test_no_parallel_actions_or_expired_preflight(self):
        self.state.s["active"] = {"node": VIA}
        self.assertEqual(self.tick(0), "no-change")
        self.transport.assert_not_called()
        self.state.s["active"] = None
        self.tick(1)
        self.state.s["history"] = [BASE + 599]
        self.assertEqual(self.tick(2), "windows-global-cooldown")
        self.state.s["history"] = []
        for i, key in ((3, "blocked"), (5, "pending")):
            self.tick(i)
            with patch.dict(self.worker.return_value, {key: True}):
                self.assertEqual(self.tick(i + 1), "windows-maintenance-busy")
        self.tick(7)
        with patch.object(recovery.time, "monotonic", side_effect=[0, 61]):
            self.assertEqual(self.tick(8), "windows-preflight-expired")
        self.assertFalse(self.requests)

    def test_lost_ack_and_verification_timeout_latch_until_recovered(self):
        self.tick(0)

        def lost(command, timeout):
            out = self.send(command, timeout)
            if "-Action Request" in command[1]:
                raise TimeoutError("lost")
            return out

        self.transport.side_effect = lost
        self.assertEqual(self.tick(1), "windows-ack-unknown")
        self.assertEqual(self.tick(2), "no-change")
        self.assertEqual(self.verify(600), "windows-unverified")
        self.assertTrue(self.state.s.get("windowsDisarmed"))
        self.state.s["history"] = []
        self.tick(160)
        self.tick(161)
        self.tick(162, healthy(BASE + 162 * 300))
        self.assertTrue(self.state.s.get("windowsDisarmed"))
        self.recovered()
        self.tick(163, healthy(BASE + 163 * 300))
        self.assertNotIn("windowsDisarmed", self.state.s)
        self.assertEqual(len(self.requests), 1)

    def test_verify_requires_exact_completed_request_and_two_good_samples(self):
        self.prepare()
        self.recovered()
        for key, bad in (("lastToken", "someone-else"), ("lastResult", "failed"),
                         ("servicePid", 40), ("serviceStart", BASE - 7200)):
            with patch.dict(self.probe, {key: bad}):
                self.assertEqual(self.verify(70), "windows-verification-incomplete")
        self.assertEqual(self.verify(80), "windows-verifying")
        with patch.dict(self.probe, result="unconfirmed"):
            self.assertEqual(self.verify(140), "windows-verification-incomplete")
        self.assertEqual(self.verify(200), "windows-verifying")
        self.assertEqual(self.verify(380), "windows-verifying")
        self.probe["servicePid"] = 81
        self.assertEqual(self.verify(440), "windows-verifying")
        self.assertEqual(self.verify(500), "windows-recovered")
        self.assertEqual(len(self.requests), 1)

    def test_measurement_binds_both_snapshots_even_when_mesh_is_offline(self):
        sample = outage()
        results = [dict(e, source=k.split(">")[0], target=k.split(">")[1]) for k, e in sample["edges"].items()]
        devices = [{"id": n, "state": "offline" if n == WIN else "online"} for n in network.guard.NAMES]

        def api(c, path, post=False):
            if path == "health":
                return {}
            if path == "control/snapshot":
                return {"data": {"devices": devices}}
            return {"data": {"startedAt": sample["startedAt"], "results": results, "state": "complete"}}

        disconnected = dict(self.status, Peer={n: p for n, p in self.status["Peer"].items() if n != WIN})
        with patch.object(network.guard, "api", side_effect=api):
            for first, last, bound in ((self.status, self.status, True),
                                       (disconnected, self.status, False), (self.status, disconnected, False)):
                with patch.object(network.guard, "status", side_effect=[first, last]):
                    observed = network.measure(self.cfg)
                self.assertIs(observed["windowsBound"], bound)
                self.assertNotIn(WIN, observed["online"])
                self.assertEqual(recovery.evidence(network.guard, self.cfg, observed),
                                 "candidate" if bound else "unbound")

    def test_disconnected_witness_after_preflight_never_dispatches(self):
        self.tick(0)
        invalid = dict(self.status, BackendState="Stopped")
        with patch.object(network.guard, "status", side_effect=[self.status, self.status, invalid]):
            self.assertEqual(self.tick(1), "windows-identity-changed")
        self.assertFalse(self.requests)
        self.assertIsNone(self.state.s["active"])

    def test_unknown_worker_failure_cannot_reuse_evidence(self):
        self.tick(0)
        self.worker.side_effect = RuntimeError("worker unavailable")
        with self.assertRaisesRegex(RuntimeError, "worker unavailable"):
            self.tick(1)
        self.worker.side_effect = None
        self.assertEqual(self.tick(2), "windows-observing")
        self.assertFalse(self.requests)

    def test_malformed_reservation_or_disabled_mode_cannot_send(self):
        task = dict(stage="windows-restart", node=WIN, token="a" * 32, pair=recovery.PAIR,
                    servicePid=40, serviceStart=BASE - 7200, created=BASE)
        for update in ({"token": "x;command"}, {"stage": "port"}, {"pair": "lerrem|nix"}, {"node": VIA}):
            with self.assertRaises(ValueError):
                recovery.remote(network.guard, self.cfg, dict(task, **update))
        with patch.dict(self.cfg, windowsRecovery="observe"), self.assertRaises(ValueError):
            recovery.remote(network.guard, self.cfg, task)
        self.transport.assert_not_called()

    def test_probe_failures_consume_evidence(self):
        for exc in (RuntimeError("ssh"), TimeoutError("timeout"), ValueError("bad JSON"),
                    subprocess.TimeoutExpired("ping", 8)):
            self.assertEqual(self.tick(0), "windows-observing")
            self.transport.side_effect = exc
            self.assertEqual(self.tick(1), "no-change")
            self.assertNotIn("windowsEvidence", self.state.s)
            self.transport.side_effect = self.send
        self.assertFalse(self.requests)


class PingParser(unittest.TestCase):
    def test_only_explicit_timeout_is_classified_as_timeout(self):
        ip = "100.64.0.1"
        timeout = f'ping "{ip}" timed out\n'
        for code, out, err, expected in (
            (1, timeout, "no reply\n", "timeout"), (0, timeout, "", "unknown"),
            (1, timeout, "access denied", "unknown"), (1, "", "no reply", "unknown"),
            (1, 'ping "100.64.0.4" timed out', "no reply", "unknown"),
            (0, f"pong from a ({ip}, 123) via TSMP in 2ms", "", "ok"),
            (0, "pong from a (100.64.0.2) via TSMP in 2ms", "", "unknown"),
            (0, "pong from a (100.64.0.10) via TSMP in 2ms", "", "unknown")):
            with patch.object(subprocess, "run", return_value=Mock(returncode=code, stdout=out, stderr=err)):
                self.assertEqual(recovery.ping(ip, True), expected)
