"""Run coordinator tests with a local stand-in. Never load an installed guard or contact a worker."""
import importlib.util
import sys
import unittest
from unittest.mock import patch


# Only this test runner redirects the exact import made by coordinator.py.
# The deployed entry point still requires its system-owned recovery module.
def load_fixture(name, path):
    if (name, path) != ("network_guard", "/usr/local/lib/screen-control-network-guard/recovery.py"):
        raise AssertionError("Unexpected dynamic import")
    return spec_from_file_location(name, __file__)


LINUX = ("nix", "echova", "lerrem")
NAMES = (*LINUX, "jiang-chenx")
DIRECT = ("lan", "internet")
RELAY = ("derp", "peer-relay")
LEASE = 600
GLOBAL_DAY_LIMIT = 1  # synthetic limit for the cooldown case


class Coordinator:
    def __init__(self, config, directory):
        self.s = {"active": None, "history": []}

    def persist(self):
        pass


def forbidden(*args, **kwargs):
    raise AssertionError("The isolated suite requires mocked network operations")


api = status = worker = run = rescue = forbidden


def allowed(history, now, limit=1):
    return sum(now - stamp < 86400 for stamp in history) < limit


def confirmed(edge, paths):
    return edge["path"] in paths and edge["responses"] > 0 and edge["attempts"] == 5


def retained(before, after, pair):
    if not set(before["online"]).issubset(after["online"]):
        return False
    for key, previous in before["edges"].items():
        result = after["edges"][key]
        if previous["path"] == "lan" and result["path"] != "lan":
            return False
        if previous["path"] in DIRECT or set(key.split(">")) == set(pair.split("|")):
            if not confirmed(result, DIRECT):
                return False
    return True


if __name__ == "__main__":
    spec_from_file_location = importlib.util.spec_from_file_location
    with patch.object(importlib.util, "spec_from_file_location", load_fixture):
        import test_network_schedule
        import test_windows_recovery
    if test_network_schedule.network.guard.__file__ != __file__:
        sys.exit("Guard fixture was not loaded")
    print("Isolated coordinator tests (synthetic guard, no device access)", flush=True)

    def load_tests(loader, tests, pattern):
        return unittest.TestSuite(loader.loadTestsFromModule(m)
                                  for m in (test_network_schedule, test_windows_recovery))

    unittest.main()
