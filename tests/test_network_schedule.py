"""Exercise coordinator decisions without changing host networking."""
import itertools
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy/network"))
import coordinator as network


def sample(stamp="round-1"):
    edges = {}
    for a, b in itertools.permutations(network.guard.NAMES, 2):
        edges[a + ">" + b] = {"path": "internet", "responses": 5, "attempts": 5}
    return {"online": list(network.guard.NAMES), "startedAt": stamp, "edges": edges}


class Recovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = network.guard.Coordinator({}, Path(temp.name))
        self.before = sample()
        self.workers = {n: {"pending": None, "blocked": False, "history": [], "serviceDigest": "unit",
                            "configDigest": "defaults"} for n in network.guard.LINUX}
        worker_patch = patch.object(network.guard, "worker", side_effect=self.worker)
        rescue_patch = patch.object(network, "check_rescue")
        self.rpc = worker_patch.start()
        self.rescue = rescue_patch.start()
        self.addCleanup(worker_patch.stop)
        self.addCleanup(rescue_patch.stop)

    def worker(self, config, node, action, request=None, token=None):
        w = self.workers[node]
        if action == "prepare":
            w["pending"] = dict(request, phase="prepared")
        return w

    def schedule(self):
        return network.schedule({}, self.state, self.before, 10000)

    def test_non_relay_never_contacts_workers(self):
        for path in ("lan", "internet", "offline", "timeout", "unavailable", "pending"):
            self.before["edges"]["nix>echova"]["path"] = path
            self.assertEqual(self.schedule(), "no-change")
        self.before["edges"]["echova>nix"]["path"] = "derp"
        self.assertEqual(self.schedule(), "no-change")
        self.before["edges"]["nix>echova"]["path"] = "internet"
        self.before["online"].remove("nix")
        self.assertEqual(self.schedule(), "no-change")
        self.rpc.assert_not_called()

    def test_relay_prepares_only_one_port_then_verifies(self):
        self.before["edges"]["nix>echova"]["path"] = "peer-relay"
        self.assertTrue(self.schedule().startswith("port-prepared"))
        self.assertEqual(self.state.s["active"]["stage"], "port")
        self.assertEqual(self.schedule(), "no-change")
        txn = self.workers["nix"]["pending"]
        txn["phase"] = "applied"
        with patch.object(network, "measure", side_effect=[sample("r2"), sample("r3")]):
            self.assertEqual(network.verify({}, self.state, 10180), "verifying")
            self.assertEqual(network.verify({}, self.state, 10240), "commit-requested")
        self.rpc.assert_called_with({}, "nix", "commit", token=txn["token"])
        self.assertEqual(self.rescue.call_count, 2)

    def test_expiry_keeps_rollback_and_cooldown(self):
        self.before["edges"]["echova>nix"]["path"] = "derp"
        self.state.s["history"] = [9990]
        self.assertEqual(self.schedule(), "cooldown")
        self.rpc.assert_not_called()
        self.state.s["history"] = []
        self.schedule()
        token = self.workers["nix"]["pending"]["token"]
        self.assertEqual(network.verify({}, self.state, 10601), "rollback-requested")
        self.rpc.assert_called_with({}, "nix", "rollback", token=token)

    def test_unconfirmed_preflight_never_prepares(self):
        self.before["edges"]["nix>echova"]["path"] = "derp"
        self.workers["lerrem"]["blocked"] = True
        with self.assertRaises(RuntimeError):
            self.schedule()
        self.assertIsNone(self.state.s["active"])
        self.rescue.assert_not_called()

    def test_unavailable_rescue_selects_other_end_before_writing(self):
        self.before["edges"]["nix>echova"]["path"] = "derp"
        self.rescue.side_effect = [RuntimeError("unreachable"), None]
        self.schedule()
        self.assertEqual(self.state.s["active"]["node"], "echova")
        self.assertIsNone(self.workers["nix"]["pending"])

    def test_failed_verification_discards_previous_good_result(self):
        self.before["edges"]["nix>echova"]["path"] = "derp"
        self.schedule()
        self.workers["nix"]["pending"]["phase"] = "applied"
        self.state.s["active"]["verified"] = {"sample": "old", "time": 10180}
        with patch.object(network, "measure", return_value=self.before):
            self.assertEqual(network.verify({}, self.state, 10240), "verification-incomplete")
        self.assertNotIn("verified", self.state.s["active"])

    def test_windows_probe_missing_or_timeout_never_changes_port(self):
        # 三个 Windows 方向都未取回，服务器一向可能超时，也可能恰好收到中继。
        for node in network.guard.LINUX:
            self.before["edges"]["jiang-chenx>" + node].update(path="unavailable", responses=0, attempts=0)
        incoming = self.before["edges"]["lerrem>jiang-chenx"]
        for path, responses in (("timeout", 0), ("timeout", 3), ("derp", 5)):
            incoming.update(path=path, responses=responses)
            self.assertEqual(self.schedule(), "no-change")
        self.rpc.assert_not_called()

    def test_slow_confirmed_windows_relay_uses_only_linux_peer(self):
        self.before["edges"]["jiang-chenx>lerrem"].update(path="derp", responses=4)
        self.before["edges"]["lerrem>jiang-chenx"].update(path="derp", responses=3)
        self.assertEqual(self.schedule(), "port-prepared jiang-chenx|lerrem lerrem")
        self.rescue.assert_called_once_with({}, "lerrem")
        self.assertEqual(len([c for c in self.rpc.call_args_list if c.args[2] == "prepare"]), 1)

    def test_final_timeout_never_counts_earlier_relay_or_reuses_direct(self):
        self.before["edges"]["jiang-chenx>lerrem"].update(path="derp")
        self.before["edges"]["lerrem>jiang-chenx"].update(path="timeout", initialRelay=True, responses=4)
        self.assertEqual(self.schedule(), "no-change")
        self.rpc.assert_not_called()

    def test_unavailable_rescue_is_not_bypassed_for_windows(self):
        self.before["edges"]["jiang-chenx>lerrem"]["path"] = "derp"
        self.rescue.side_effect = RuntimeError("unreachable")
        with self.assertRaisesRegex(RuntimeError, "救援"):
            self.schedule()
        self.assertIsNone(self.state.s["active"])
        self.assertFalse(self.state.s["history"])

    def test_verify_requires_original_direct_and_lan_paths(self):
        self.before["edges"]["lerrem>jiang-chenx"]["path"] = "derp"
        self.before["edges"]["lerrem>echova"]["path"] = "lan"
        self.schedule()
        self.workers["lerrem"]["pending"]["phase"] = "applied"
        for key, status in (("lerrem>echova", "internet"), ("nix>echova", "derp"),
                            ("jiang-chenx>lerrem", "timeout")):
            after = sample("after")
            after["edges"]["lerrem>echova"]["path"] = "lan"
            after["edges"][key]["path"] = status
            with patch.object(network, "measure", return_value=after):
                self.assertEqual(network.verify({}, self.state, 10180), "verification-incomplete")
        self.assertFalse(any(c.args[2] == "commit" for c in self.rpc.call_args_list))


    def test_watchdog_finishes_between_inspect_and_rollback(self):
        self.before["edges"]["lerrem>jiang-chenx"]["path"] = "derp"
        self.schedule()
        token = self.state.s["active"]["token"]
        worker = self.workers["lerrem"]

        def racing(config, node, action, request=None, token=None):
            if action == "rollback":
                worker.update(pending=None, last={"result": "rolled-back", "token": token, "before": "defaults"})
                raise RuntimeError("worker already finished")
            return self.workers[node]

        self.rpc.side_effect = racing
        self.assertEqual(network.verify({}, self.state, 10601), "rolled-back")
        self.assertIsNone(self.state.s["active"])
        self.assertEqual(self.state.s["last"]["token"], token)
        self.assertEqual(len([c for c in self.rpc.call_args_list if c.args[2] == "rollback"]), 1)

    def test_failed_rollback_does_not_accept_unmatched_or_blocked_worker(self):
        self.before["edges"]["lerrem>jiang-chenx"]["path"] = "derp"
        self.schedule()
        token = self.state.s["active"]["token"]
        worker = self.workers["lerrem"]
        for bad in ({"last": {}}, {"blocked": True}, {"configDigest": "changed"}, {"pending": {"token": token}},
                    {"last": {"result": "rolled-back", "token": "other", "before": "defaults"}},
                    {"last": {"result": "rollback-failed", "token": token, "before": "defaults"}}):
            final = dict(worker, pending=None, last={"result": "rolled-back", "token": token, "before": "defaults"})
            final.update(bad)
            self.rpc.side_effect = [*(self.workers[n] for n in network.guard.LINUX), RuntimeError("rollback"), final]
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                network.verify({}, self.state, 10601)
            self.assertEqual(self.state.s["active"]["token"], token)


class Measurement(unittest.TestCase):
    def setUp(self):
        self.config = {"local": "lerrem", "nodes": {n: {"id": "id-" + n} for n in network.guard.NAMES}}
        self.results = [dict(r, source=k.split(">")[0], target=k.split(">")[1])
                        for k, r in sample()["edges"].items()]
        self.elapsed = self.posts = self.snapshots = 0
        self.finish = 35
        self.stamp = "round"
        self.offline = None
        self.throttled = False
        self.peers = {n: {"ID": "id-" + n, "Online": True} for n in network.guard.NAMES if n != "lerrem"}
        for target, key, fake in (
                (network.guard, "status", lambda c: {"Peer": self.peers}),
                (network.guard, "api", self.api),
                (network.time, "monotonic", lambda: self.elapsed),
                (network.time, "sleep", self.sleep)):
            stub = patch.object(target, key, side_effect=fake)
            stub.start()
            self.addCleanup(stub.stop)

    def sleep(self, delay):
        self.elapsed += delay

    def api(self, config, path, post=False):
        if path == "health":
            return {}
        if path == "control/snapshot":
            self.snapshots += 1
            return {"data": {"devices": [
                {"id": n, "state": "offline" if n == self.offline and self.snapshots == 2 else "online"}
                for n in network.guard.NAMES]}}
        self.assertEqual(path, "network/tests")
        if post:
            self.posts += 1
            if self.throttled and self.posts == 1:
                raise network.HTTPError("test", 429, "", {}, None)
            return {"data": {"startedAt": "round"}}
        return {"data": {"startedAt": self.stamp, "state": "running" if self.elapsed < self.finish else "complete",
                         "results": self.results}}

    def test_slow_round_keeps_identity_and_all_directions(self):
        self.finish = 90
        self.throttled = True
        measured = network.measure(self.config)
        self.assertEqual(self.posts, 2)
        self.assertEqual(self.elapsed, 90)
        self.assertEqual(len(measured["edges"]), 12)
        self.assertEqual(measured["online"], sorted(network.guard.NAMES))

    def test_take_intersection_of_real_node_identity_and_latest_agents(self):
        self.offline = "jiang-chenx"
        self.peers["nix"]["ID"] = "unregistered"
        self.peers["echova"]["Online"] = False
        self.assertEqual(network.measure(self.config)["online"], ["lerrem"])

    def test_do_not_mix_rounds_or_incomplete_sets(self):
        self.stamp = "different"
        with self.assertRaisesRegex(RuntimeError, "轮次"):
            network.measure(self.config)
        self.stamp = "round"
        last = self.results.pop()
        with self.assertRaisesRegex(ValueError, "不完整"):
            network.measure(self.config)
        self.results.append(self.results[0])
        with self.assertRaisesRegex(ValueError, "集合无效"):
            network.measure(self.config)
        self.results[-1] = dict(last, target="unregistered")
        with self.assertRaisesRegex(ValueError, "集合无效"):
            network.measure(self.config)

    def test_hung_job_is_bounded_and_does_not_repost(self):
        self.finish = 300
        with self.assertRaisesRegex(RuntimeError, "未按时完成"):
            network.measure(self.config)
        self.assertEqual(self.posts, 1)
        self.assertEqual(self.elapsed, network.ROUND_TIMEOUT)
