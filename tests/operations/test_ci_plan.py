"""验证 CI 范围选择、Git 重命名与保守回退，防止检查被意外跳过。"""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("ci_plan", ROOT / "ops/ci/plan.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CIPlanTests(unittest.TestCase):
    def test_document_only_pr_does_not_run_builds_or_codeql(self):
        plan = MODULE.select("pull_request", ["README.md", "docs/USAGE.md", ".github/ISSUE_TEMPLATE/help.yml"])
        self.assertFalse(any(plan[key] for key in (*MODULE.MODULES, "compat", "codeql")))
        self.assertTrue(plan["codeql_matrix"]["include"])

    def test_frontend_and_backend_changes_have_independent_checks(self):
        web = MODULE.select("pull_request", ["bridge/web/src/app/App.tsx", "bridge/web/src/styles.css"])
        self.assertEqual([key for key in MODULE.MODULES if web[key]], ["web"])
        self.assertEqual(web["languages"], ["javascript-typescript"])
        go = MODULE.select("pull_request", ["bridge/internal/g0files/worker.go"])
        self.assertEqual([key for key in MODULE.MODULES if go[key]], ["go"])
        self.assertEqual(go["languages"], ["go"])

    def test_locks_and_shared_assets_select_consumers(self):
        for path, expected in [
            ("bridge/web/pnpm-lock.yaml", {"web"}), ("bridge/go.mod", {"go"}),
            ("web/prototype/pnpm-lock.yaml", {"web"}), ("Cargo.lock", {"native"}),
            ("deploy/network/probe.patch", {"go", "operations"}),
            ("deploy/wayland-portal/clipboard.go", {"go", "operations"}),
            ("web/viewer.html", {"web", "native"}), ("web/workbench.js", {"web", "native"}),
            ("media/windows.py", {"native", "operations"}),
            ("deploy/direct-files/useDirectCopy.ts", {"web", "operations"}),
            ("deploy/direct-files/endpoint.go", {"web", "go", "operations"}),
            ("tests/file-reconnect.cjs", {"web", "operations"}),
        ]:
            with self.subTest(path=path):
                plan = MODULE.select("pull_request", [path])
                self.assertEqual({key for key in MODULE.MODULES if plan[key]}, expected)

    def test_languages_follow_embedded_sources(self):
        plan = MODULE.select("pull_request", ["media/x11.py", "web/workbench.js"])
        self.assertEqual(plan["languages"], ["javascript-typescript", "python", "rust"])
        self.assertTrue(plan["codeql"])

    def test_unknown_scope_and_shared_controls_select_all(self):
        for paths in [None, ["unknown/build.cfg"], [".github/workflows/ci.yml"], ["ops/ci/plan.py"],
                      ["ops/version.py"], ["Cargo.toml"]]:
            with self.subTest(paths=paths):
                plan = MODULE.select("pull_request", paths)
                self.assertTrue(all(plan[key] for key in MODULE.MODULES))
                self.assertEqual(plan["languages"], list(MODULE.LANGUAGES))
                self.assertFalse(plan["compat"])

    def test_main_and_manual_keep_full_checks_and_compatibility(self):
        for event in ["push", "workflow_dispatch"]:
            plan = MODULE.select(event, ["README.md"])
            self.assertTrue(all(plan[key] for key in (*MODULE.MODULES, "compat", "codeql")))

    def test_git_rename_includes_removed_code_and_added_document(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()
            git("init", "-q")
            git("config", "user.email", "ci@example.invalid")
            git("config", "user.name", "CI 测试")
            git("config", "commit.gpgsign", "false")
            (root / "web").mkdir()
            (root / "web/source.ts").write_text("export const value = 1;\n")
            git("add", ".")
            git("commit", "-qm", "初始夹具")
            base = git("rev-parse", "HEAD")
            git("mv", "web/source.ts", "README.md")
            git("commit", "-qm", "重命名夹具")
            paths = MODULE.changed_paths(root, "pull_request", base, git("rev-parse", "HEAD"))
            self.assertEqual(set(paths), {"web/source.ts", "README.md"})
            self.assertTrue(MODULE.select("pull_request", paths)["web"])
            self.assertIsNone(MODULE.changed_paths(root, "pull_request", "--help", base))
            self.assertIsNone(MODULE.changed_paths(root, "push", "0" * 40, base))
            self.assertIsNone(MODULE.changed_paths(root, "pull_request", "f" * 40, base))

    def test_probe_patch_whitespace_is_preserved_without_exempting_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

            git("init", "-q")
            git("config", "user.email", "ci@example.invalid")
            git("config", "user.name", "CI 测试")
            git("config", "commit.gpgsign", "false")
            (root / ".gitattributes").write_bytes((ROOT / ".gitattributes").read_bytes())
            git("add", ".")
            git("commit", "-qm", "属性夹具")
            base = git("rev-parse", "HEAD")
            relative = "deploy/network/probe.patch"
            patch = root / relative
            patch.parent.mkdir(parents=True)
            original = (ROOT / relative).read_bytes()
            patch.write_bytes(original)
            git("add", ".")
            git("commit", "-qm", "原生补丁夹具")
            head = git("rev-parse", "HEAD")
            for event in ["pull_request", "push"]:
                self.assertEqual(MODULE.changed_paths(root, event, base, head), [relative])
            self.assertEqual(patch.read_bytes(), original)
            self.assertTrue(MODULE.select("pull_request", [relative])["go"])

            # 同目录头文件、普通源码及范围外补丁仍拒绝行尾空白和空格后制表符。
            for relative in ["deploy/network/example.go", "web/source.ts", "other.patch"]:
                with self.subTest(path=relative):
                    base = git("rev-parse", "HEAD")
                    source = root / relative
                    source.parent.mkdir(parents=True, exist_ok=True)
                    source.write_text(" \tvalue; \n", encoding="utf-8")
                    git("add", ".")
                    git("commit", "-qm", "空白错误夹具")
                    with self.assertRaises(subprocess.CalledProcessError) as raised:
                        MODULE.changed_paths(root, "push", base, git("rev-parse", "HEAD"))
                    self.assertEqual(raised.exception.returncode, 2)

    def test_document_links_handle_deleted_files_and_ignore_examples(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docs").mkdir()
            (root / "README.md").write_text("[说明](docs/with%20space.md#标题)\n```md\n[例子](missing.md)\n```\n")
            (root / "docs/with space.md").write_text("# 标题\n")
            MODULE.check_documents(root, ["README.md", "deleted.md"])
            (root / "docs/with space.md").unlink()
            with self.assertRaisesRegex(ValueError, "本地链接不存在"):
                MODULE.check_documents(root, ["README.md"])


if __name__ == "__main__":
    unittest.main()
