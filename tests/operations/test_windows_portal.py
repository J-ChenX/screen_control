"""Test the Windows portal launcher without a real network, proxy or desktop."""
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "deploy/windows/open_portal.py"
SPEC = importlib.util.spec_from_file_location("open_portal", SCRIPT)
portal = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(portal)

LOCAL = "100.64.0.10"
REMOTE = "100.64.0.20"


def state():
    return {
        "BackendState": "Running",
        "Self": {"TailscaleIPs": [LOCAL]},
        "Peer": {"nodekey": {"ID": "registered", "Online": False,
                             "DNSName": "portal.example.ts.net.",
                             "TailscaleIPs": ["fd7a:115c:a1e0::1", REMOTE]}},
    }


class PortalTests(unittest.TestCase):
    def setUp(self):
        http = patch.object(portal.http.client, "HTTPConnection")
        self.http = http.start()
        self.addCleanup(http.stop)
        self.conn = self.http.return_value
        self.conn.sock.getsockname.return_value = (LOCAL, 45678)
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = b'<script defer src="/fleet.js"></script>'

    def test_requeries_peer_and_does_not_require_an_online_hint_or_ping(self):
        info = state()
        self.assertEqual(portal.addresses(info, "registered"), (LOCAL, REMOTE))
        info["Peer"]["nodekey"]["TailscaleIPs"] = ["100.64.1.17"]
        self.assertEqual(portal.addresses(info, "registered"), (LOCAL, "100.64.1.17"))

    def test_stopped_missing_replaced_or_unexpected_address(self):
        info = state()
        target = info["Peer"]["nodekey"]
        for bad in (
            dict(info, BackendState="Stopped"),
            dict(info, Peer=None),
            dict(info, Peer={"other": dict(target, ID="replacement")}),
            dict(info, Peer={"a": target, "b": target}),
            dict(info, Peer={"a": dict(target, TailscaleIPs=["192.0.2.3"])}),
            dict(info, Self={}),
        ):
            with self.subTest(state=bad), self.assertRaises(portal.Unavailable):
                portal.addresses(bad, "registered")
        self.http.assert_not_called()

    def test_other_vpn_route_never_gets_an_http_request(self):
        self.conn.sock.getsockname.return_value = ("192.0.2.4", 45678)
        with self.assertRaisesRegex(portal.Unavailable, "路由"):
            portal.check_portal(LOCAL, REMOTE, 8445)
        self.conn.request.assert_not_called()
        self.conn.close.assert_called_once()

    def test_no_redirects_or_unrelated_pages(self):
        for code in (302, 403, 500, 200):
            self.response.status = code
            self.response.read.return_value = b"Proxy sign-in"
            with self.subTest(code=code), self.assertRaises(portal.Unavailable):
                portal.check_portal(LOCAL, REMOTE, 8445)
        self.assertEqual(self.http.call_count, 4)
        self.assertEqual(self.conn.close.call_count, 4)

    def test_connect_failure_is_not_a_successful_launch(self):
        self.conn.connect.side_effect = TimeoutError
        with self.assertRaisesRegex(portal.Unavailable, "8445"):
            portal.check_portal(LOCAL, REMOTE, 8445)
        self.conn.request.assert_not_called()
        self.conn.close.assert_called_once()

    def test_launch_uses_direct_ip_and_isolated_profile_even_with_a_proxy(self):
        with patch.object(portal, "status", return_value=state()), \
                patch.object(portal.subprocess, "Popen") as spawn, \
                patch.object(Path, "is_file", return_value=True), \
                patch.dict(os.environ, ProgramFiles="Programs", LOCALAPPDATA="Local Data",
                           HTTP_PROXY="http://127.0.0.1:1", NO_PROXY=""), \
                patch.object(sys, "argv", ["open_portal.py", "registered", "8445"]):
            self.assertEqual(portal.main(), 0)
            spawn.assert_called_once()
            command = spawn.call_args.args[0]
            self.assertIn("--no-proxy-server", command)
            self.assertIn(f"--app=http://{REMOTE}:8445/", command)
            profile = Path("Local Data") / "ScreenControlNextPortal/Chrome"
            self.assertIn(f"--user-data-dir={profile}", command)
            self.http.assert_called_once_with(REMOTE, 8445, timeout=5)
            self.conn.request.assert_called_once_with("GET", "/", headers={"Connection": "close"})
            self.conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
