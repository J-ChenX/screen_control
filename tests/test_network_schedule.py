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

    def loss(self, stamp, key="jiang-chenx>echova", responses=4, path="timeout"):
        observation = sample(stamp)
        observation["edges"][key].update(path=path, responses=responses)
        return observation

    def tick(self, index, observation=None, offset=0):
        data = observation if observation is not None else self.loss(f"s{index}")
        return network.schedule({}, self.state, data, 9000 + index * 300 + offset)

    def start_loss(self, confirmation=None):
        for i in range(2):
            self.assertEqual(self.tick(i), "no-change")
        with patch.object(network, "measure", return_value=confirmation or self.loss("recheck")) as measure:
            outcome = self.tick(2)
            measure.assert_called_once_with({})
            return outcome

    def test_sustained_partial_timeout_starts_one_protected_transaction(self):
        self.assertEqual(self.start_loss(), "port-prepared echova|jiang-chenx echova")
        self.assertEqual(self.state.s["active"]["reason"], "loss")
        self.rescue.assert_called_once_with({}, "echova")
        self.assertEqual(len(self.state.s["history"]), 1)
        self.assertNotIn("lossWindow", self.state.s)
        self.assertEqual(self.tick(3), "no-change")
        self.assertEqual(len([c for c in self.rpc.call_args_list if c.args[2] == "prepare"]), 1)

    def test_direct_last_packet_can_still_have_persistent_loss(self):
        with patch.object(network, "measure", return_value=self.loss("confirm", path="internet")) as m:
            out = [self.tick(i, self.loss(str(i), path="internet")) for i in range(5)]
        self.assertEqual(out, ["no-change"] * 4 + ["port-prepared echova|jiang-chenx echova"])
        m.assert_called_once()

    def test_two_heavy_rounds_work_even_when_final_response_is_direct(self):
        with patch.object(network, "measure", return_value=self.loss("fresh", path="internet")):
            out = [self.tick(i, self.loss(str(i), responses=r, path="internet"))
                   for i, r in enumerate((3, 4, 3))]
        self.assertEqual(out, ["no-change", "no-change", "port-prepared echova|jiang-chenx echova"])

    def test_one_severe_spike_and_two_minor_drops_are_not_enough(self):
        with patch.object(network, "measure") as m:
            for i, count in enumerate((4, 1, 4, 4)):
                self.assertEqual(self.tick(i, self.loss(str(i), responses=count, path="internet")), "no-change")
            m.assert_not_called()
        self.rpc.assert_not_called()

    def test_last_packet_success_breaks_only_the_timeout_streak(self):
        with patch.object(network, "measure", return_value=self.loss("fresh")) as m:
            for i, path in enumerate(("timeout", "internet", "timeout", "timeout")):
                self.assertEqual(self.tick(i, self.loss(str(i), path=path)), "no-change")
            m.assert_not_called()
            self.assertEqual(self.state.s["lossWindow"]["timeouts"]["echova|jiang-chenx"], 2)
            self.assertTrue(self.tick(4).startswith("port-prepared"))
            m.assert_called_once()

    def test_persisted_pre_tier_state_loads_conservatively(self):
        self.tick(0)
        self.tick(1)
        self.state.s["lossWindow"].pop("timeouts")
        with patch.object(network, "measure") as m:
            self.assertEqual(self.tick(2), "no-change")
            m.assert_not_called()

    def test_repeated_one_way_drop_with_healthy_reverse_can_recover(self):
        with patch.object(network, "measure", return_value=self.loss("confirm", responses=0)):
            for i in range(3):
                out = self.tick(i, self.loss(str(i), responses=0))
        self.assertTrue(out.startswith("port-prepared"))

    def test_directions_can_alternate_but_device_pairs_cannot(self):
        with patch.object(network, "measure", return_value=self.loss("fresh", "echova>jiang-chenx")) as m:
            for i in range(6):
                key = "jiang-chenx>echova" if i % 2 else "lerrem>nix"
                self.assertEqual(self.tick(i, self.loss(str(i), key)), "no-change")
            m.assert_not_called()
            self.assertEqual(self.tick(6, self.loss("back", "echova>jiang-chenx")), "no-change")
            self.assertTrue(self.tick(7).startswith("port-prepared"))
            m.assert_called_once()

    def test_gaps_recovery_and_duplicate_rounds_do_not_count(self):
        with patch.object(network, "measure") as m:
            for i in (0, 1, 3, 4):
                self.assertEqual(self.tick(i), "no-change")
            self.tick(5, sample("healed"))
            self.tick(6)
            self.tick(6)
            self.tick(7, self.loss("s6"))
            self.tick(8)
            self.tick(8, self.loss("another-manual"), offset=40)
            self.tick(9)
            m.assert_not_called()
            self.rpc.assert_not_called()

    def test_offline_unavailable_invalid_or_silent_pairs_break_continuity(self):
        with patch.object(network, "measure") as m:
            for mode in ("offline", "missing", "incomplete", "invalid", "boolean", "silent", "impossible"):
                self.state.s.pop("lossWindow", None)
                self.tick(0)
                self.tick(1)
                middle = self.loss("invalid")
                edge = middle["edges"]["jiang-chenx>echova"]
                if mode == "offline":
                    middle["online"].remove("echova")
                elif mode == "missing":
                    edge.update(path="unavailable", attempts=0, responses=0)
                elif mode == "incomplete":
                    edge.update(attempts=4, responses=2)
                elif mode == "invalid":
                    edge.update(responses=-1)
                elif mode == "boolean":
                    edge.update(responses=True)
                elif mode == "silent":
                    edge.update(responses=0)
                    middle["edges"]["echova>jiang-chenx"].update(path="timeout", responses=0)
                else:
                    edge.update(path="timeout", responses=5)
                self.assertEqual(self.tick(2, middle), "no-change", mode)
                self.assertEqual(self.tick(3), "no-change", mode)
                self.assertEqual(self.tick(4), "no-change", mode)
            m.assert_not_called()
            self.rpc.assert_not_called()

    def test_fresh_recheck_must_confirm_same_pair(self):
        for data in (sample("clean"), self.loss("other", "nix>lerrem"), self.loss("s2"), self.loss("s0")):
            self.state.s.pop("lossWindow", None)
            self.assertEqual(self.start_loss(data), "loss-unconfirmed")
        self.assertIsNone(self.state.s["active"])
        self.assertEqual(self.state.s["history"], [])
        self.rpc.assert_not_called()

    def test_failed_confirmation_requires_new_streak(self):
        self.tick(0)
        self.tick(1)
        with patch.object(network, "measure", side_effect=TimeoutError("confirmation")):
            with self.assertRaisesRegex(TimeoutError, "confirmation"):
                self.tick(2)
        self.assertEqual(self.tick(3), "no-change")
        self.assertEqual(self.tick(4), "no-change")
        self.rpc.assert_not_called()

    def test_no_reuse_of_older_sample_in_loss_window(self):
        with patch.object(network, "measure") as m:
            self.tick(0)
            self.tick(1)
            self.assertEqual(self.tick(2, self.loss("s0")), "no-change")
            self.assertEqual(self.tick(3), "no-change")
            m.assert_not_called()

    def test_clean_recheck_resets_old_evidence(self):
        self.start_loss(sample("clean"))
        self.assertEqual(self.tick(3), "no-change")
        self.assertEqual(self.tick(4), "no-change")
        self.rpc.assert_not_called()

    def test_worst_loss_first_when_multiple_pairs_qualify(self):
        def multiple(stamp):
            data = self.loss(stamp)
            data["edges"]["lerrem>nix"].update(path="timeout", responses=2)
            return data
        with patch.object(network, "measure", return_value=multiple("last")):
            for i in range(3):
                result = self.tick(i, multiple(str(i)))
        self.assertEqual(result, "port-prepared lerrem|nix nix")
        self.assertIsNone(self.workers["echova"]["pending"])

    def test_loss_obeys_rescue_global_limit_blockage_and_active_leases(self):
        self.tick(0)
        self.tick(1)
        with patch.object(network, "measure", return_value=self.loss("confirm")) as m:
            self.state.s["history"] = [9570]
            self.assertEqual(self.tick(2), "cooldown")
            m.assert_not_called()
            self.state.s["history"] = []
            self.workers["lerrem"]["blocked"] = True
            with self.assertRaisesRegex(RuntimeError, "阻断"):
                self.tick(3)
            self.workers["lerrem"].update(blocked=False, pending={"token":"unrelated"})
            with self.assertRaisesRegex(RuntimeError, "事务"):
                self.tick(4)
            self.workers["lerrem"]["pending"] = None
            self.rescue.side_effect = RuntimeError("no rescue")
            with self.assertRaisesRegex(RuntimeError, "救援"):
                self.tick(5)
        self.assertIsNone(self.state.s["active"])
        self.assertEqual(self.state.s["history"], [])

    def test_strict_loss_acceptance_keeps_both_baselines(self):
        last = self.loss("confirm")
        last["edges"]["nix>lerrem"].update(path="timeout", responses=1)
        self.start_loss(last)
        self.workers["echova"]["pending"]["phase"] = "applied"
        ok = sample("v0")
        degraded = self.loss("v1", "nix>lerrem")
        a, b = (self.loss(stamp, path="internet") for stamp in ("v2", "v3"))
        with patch.object(network, "measure", side_effect=[ok, degraded, a, b, sample("v4")]):
            out = [network.verify({}, self.state, 9780 + i * 60) for i in range(5)]
        self.assertEqual(out, ["verifying", "verification-incomplete", "verifying", "verifying", "commit-requested"])
        self.assertEqual(self.rescue.call_count, 2)

    def test_lost_prepare_ack_cannot_be_replayed(self):
        self.tick(0)
        self.tick(1)
        def lost(*args, **kwargs):
            if args[2] == "prepare":
                raise TimeoutError("ack")
            return self.worker(*args, **kwargs)
        self.rpc.side_effect = lost
        with patch.object(network, "measure", return_value=self.loss("fresh")):
            with self.assertRaises(TimeoutError):
                self.tick(2)
        self.assertEqual(self.tick(3), "no-change")
        self.assertEqual(len(self.state.s["history"]), 1)
        self.assertIsNotNone(self.state.s["active"])

    def test_failed_loss_transaction_backs_off_globally_but_does_not_block_relay(self):
        self.start_loss()
        active = self.state.s["active"]
        self.workers["echova"].update(pending=None, last={"token":active["token"], "result":"rolled-back"})
        self.assertEqual(network.verify({}, self.state, 10260), "rolled-back")
        self.assertEqual(self.state.s["lossNextAt"], active["created"] + 10800)
        self.state.s["history"] = []  # 单独验证新增的退避，隔离替身的全局上限只有一次。
        with patch.object(network, "measure") as m:
            for i in range(6, 20):
                result = self.tick(i, self.loss(str(i), "nix>lerrem"))
            self.assertEqual(result, "loss-backoff")
            m.assert_not_called()
            urgent = self.loss("relay", "nix>lerrem", responses=5, path="derp")
            self.assertTrue(self.tick(20, urgent).startswith("port-prepared"))
            m.assert_not_called()

    def test_successful_loss_attempt_waits_one_hour_then_requires_new_check(self):
        self.start_loss()
        active = self.state.s["active"]
        self.workers["echova"].update(pending=None, last={"token":active["token"], "result":"committed"})
        self.assertEqual(network.verify({}, self.state, 9900), "committed")
        self.assertEqual(self.state.s["lossNextAt"], active["created"] + 3600)
        self.state.s["history"] = []
        with patch.object(network, "measure", return_value=self.loss("fresh")) as m:
            for i in range(4, 14):
                result = self.tick(i)
            self.assertEqual(result, "loss-backoff")
            m.assert_not_called()
            self.assertTrue(self.tick(14).startswith("port-prepared"))
            m.assert_called_once()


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
