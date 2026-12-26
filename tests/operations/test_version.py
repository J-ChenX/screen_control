"""Exercise releases on tiny synthetic copies, never tag the working repository."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("version", ROOT / "ops/version.py")
version = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(version)


class VersionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.log = self.root / "CHANGELOG.md"
        self.log.write_text("# Changelog\n\n## 未发布\n\n- A feature\n\n## 0.2.0\n\n- A fix\n", encoding="utf-8")
        package = 'name = "screen-control-next"\nversion = "0.2.0"\n'
        (self.root / "Cargo.toml").write_text("[package]\n" + package, encoding="utf-8")
        (self.root / "Cargo.lock").write_text('[[package]]\nname = "other"\nversion = "0.2.0"\n\n[[package]]\n' + package, encoding="utf-8")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def test_bump_preserves_dependencies_and_previous_notes(self):
        self.assertEqual(version.bump(self.root, "0.3.0-rc.1"), "0.3.0-rc.1")
        self.assertIn('name = "other"\nversion = "0.2.0"', (self.root / "Cargo.lock").read_text(encoding="utf-8"))
        self.assertIn("## 0.3.0-rc.1\n\n- A feature\n\n## 0.2.0\n\n- A fix", self.log.read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            version.bump(self.root, "0.3.0")
        self.log.write_text(self.log.read_text(encoding="utf-8").replace("## 未发布\n", "## 未发布\n\n- Ready\n"), encoding="utf-8")
        self.assertEqual(version.bump(self.root, "0.3.0"), "0.3.0")
        self.assertLess(version.order("1.0.0-rc.9"), version.order("1.0.0-rc.10"))

    def test_reject_invalid_numbers_and_divergence(self):
        for bad in ("v0.3.0", "0.3", "0.03.0", "0.3.0-rc.0", "0.2.0", "0.2.0-rc.2", "0.1.1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                version.bump(self.root, bad)
        self.assertEqual(version.check(self.root), "0.2.0")
        self.log.write_text(self.log.read_text(encoding="utf-8").replace("0.2.0", "0.2.1"), encoding="utf-8")
        with self.assertRaises(ValueError):
            version.check(self.root)
        version_file = self.root / "Cargo.lock"
        version_file.write_text(version_file.read_text(encoding="utf-8").replace("0.2.0", "0.3.0"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Cargo.lock"):
            version.check(self.root)

    def test_release_requires_correct_tag_and_clean_checkout(self):
        self.assertEqual(version.revision(self.root), "unknown")
        version.bump(self.root, "0.3.0")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "--no-gpg-sign", "-qm", "test")
        self.assertEqual(version.check(self.root, "v0.3.0"), "0.3.0")
        self.assertEqual(version.revision(self.root), self.git("rev-parse", "HEAD"))
        with self.assertRaises(ValueError):
            version.check(self.root, "v0.4.0")
        archive = self.root / "archive"
        archive.mkdir()
        self.assertEqual(version.revision(archive), "unknown")
        (self.root / "new").touch()
        with self.assertRaises(ValueError):
            version.check(self.root, "v0.3.0")
        self.git("add", "new")
        self.assertTrue(version.revision(self.root).endswith("-dirty"))
        self.git("tag", "--no-sign", "v0.3.0")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "--no-gpg-sign", "-qm", "next")
        with self.assertRaisesRegex(ValueError, "其他提交"):
            version.check(self.root, "v0.3.0")
