import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location("check_public", Path(__file__).resolve().parents[2] / "ops/ci/check_public.py")
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


class PublicTreeTests(unittest.TestCase):
    def test_local_paths_stay_private_even_when_force_added(self):
        for name in ("lab/fleet-result.json", ".env", "private/fleet.env", "operator",
                     "tmp/device-operator", "ssh-report.json", "target/service", "secrets/id"):
            self.assertTrue(list(check.findings(name, b"")), name)
        self.assertEqual(list(check.findings("deploy/fleet.env.example", b"HOST=100.64.0.20")), [])

    def test_reject_private_values_without_echoing_them(self):
        for data in ("100." + "85.2.4", "demo." + "taildeadbeef." + "ts.net", "-----BEGIN " + "OPENSSH PRIVATE KEY-----"):
            report = list(check.findings("build.sh", data.encode()))
            self.assertTrue(report)
            self.assertNotIn(data, str(report))

    def test_examples(self):
        self.assertFalse(list(check.findings("sample.txt", b"100.64.1.2 127.0.0.1 x.example.ts.net")))
