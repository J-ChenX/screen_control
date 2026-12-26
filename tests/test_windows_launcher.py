"""Exercise login startup without launching a real desktop service."""
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest
from unittest.mock import patch


class LauncherTests(unittest.TestCase):
    def setUp(self):
        flag = patch("subprocess.CREATE_NO_WINDOW", 0, create=True)
        flag.start()
        self.addCleanup(flag.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.launcher = self.root / "launch.py"
        shutil.copyfile(Path(__file__).parents[1] / "deploy/windows/launch.py", self.launcher)
        (self.root / "listen.json").write_text(
            '{"listen":"100.64.0.10:18445","fleet":"100.64.0.20:8445"}', encoding="utf-8"
        )

    def test_login_waits_for_correct_interface_and_preserves_rate(self):
        (self.root / "default-mbps").write_text("20\n", encoding="utf-8-sig")
        unavailable = OSError()
        unavailable.winerror = 10049
        with patch("socket.socket") as socket, patch("time.sleep") as sleep, patch("subprocess.run") as run:
            bind = socket.return_value.__enter__.return_value.bind
            bind.side_effect = [unavailable, None]
            run.return_value.returncode = 0
            with self.assertRaises(SystemExit) as exit_status:
                runpy.run_path(str(self.launcher))
            self.assertEqual(exit_status.exception.code, 0)
            self.assertEqual([call.args[0] for call in bind.call_args_list], [("100.64.0.10", 0)] * 2)
            sleep.assert_called_once_with(2)
            run.assert_called_once()
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["SCREEN_CONTROL_NEXT_LISTEN"], "100.64.0.10:18445")
            self.assertEqual(env["SCREEN_CONTROL_NEXT_DEFAULT_MBPS"], "20")

    def test_other_bind_errors_fail_without_starting(self):
        denied = OSError()
        denied.winerror = 10013
        with patch("socket.socket") as socket, patch("time.sleep") as sleep, patch("subprocess.run") as run:
            socket.return_value.__enter__.return_value.bind.side_effect = denied
            with self.assertRaises(SystemExit) as exit_status:
                runpy.run_path(str(self.launcher))
            self.assertEqual(exit_status.exception.code, 1)
            sleep.assert_not_called()
            run.assert_not_called()
