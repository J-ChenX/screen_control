"""Next release numbers, source stamps and tag checks. Compatible with Python 3.10."""
import argparse
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NUMBER = r"(0|[1-9][0-9]*)"
SEMVER = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-rc\.([1-9][0-9]*))?")
PACKAGE = re.compile(r'(?m)^name = "screen-control-next"\nversion = "([^"]+)"$')
PENDING = "## 未发布\n"


def order(value):
    match = SEMVER.fullmatch(value)
    if not match or len(value) > 48:
        raise ValueError("版本应为 X.Y.Z 或 X.Y.Z-rc.N，数字不加前导零，N 从 1 开始")
    major, minor, patch, rc = match.groups()
    return int(major), int(minor), int(patch), rc is None, int(rc or 0)


def revision(root):
    def git(*args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", *args], cwd=root, stderr=subprocess.DEVNULL
        ).strip()

    try:
        if git("rev-parse", "--show-prefix"):
            return "unknown"
        sha = git("rev-parse", "--verify", "HEAD")
        if not re.fullmatch(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?", sha):
            return "unknown"
        dirty = git("status", "--porcelain", "--untracked-files=normal")
        return sha.decode("ascii") + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def read_version(text):
    matches = PACKAGE.findall(text)
    if len(matches) != 1:
        raise ValueError("需要唯一的 screen-control-next 包名及紧随其后的版本行")
    order(matches[0])
    return matches[0]


def check(root, tag=None):
    version = read_version((root / "Cargo.toml").read_text(encoding="utf-8"))
    if read_version((root / "Cargo.lock").read_text(encoding="utf-8")) != version:
        raise ValueError("Cargo.lock 中的项目版本与 Cargo.toml 不一致")
    log = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    if log.count(PENDING) != 1:
        raise ValueError("CHANGELOG.md 需要唯一的「未发布」段落")
    pending, sep, releases = log.split(PENDING)[1].partition("\n## ")
    heading, _, body = releases.partition("\n")
    if not sep or heading != version or not body.partition("\n## ")[0].strip():
        raise ValueError(f"CHANGELOG.md 最新版本应为 {version} 并包含变更说明")
    if tag is not None:
        if tag != "v" + version:
            raise ValueError(f"发布标签应为 v{version}")
        if pending.strip():
            raise ValueError("发布前请归入本版或移出尚未发布的说明")
        source = revision(root)
        if source == "unknown" or source.endswith("-dirty"):
            raise ValueError("发布需要干净的 Git 检出")
        existing = subprocess.check_output(
            ["git", "tag", "--list", tag], cwd=root, text=True
        ).strip()
        if existing and subprocess.check_output(
            ["git", "rev-list", "-1", "refs/tags/" + tag], cwd=root, text=True
        ).strip() != source:
            raise ValueError(f"{tag} 已指向其他提交，请提高版本号")
    return version


def bump(root, new):
    old = check(root)
    if order(new) <= order(old):
        raise ValueError(f"新版本必须高于 {old}")
    log = root / "CHANGELOG.md"
    before, _, after = log.read_text(encoding="utf-8").partition(PENDING)
    if not after.partition("\n## ")[0].strip():
        raise ValueError("请先在 CHANGELOG.md 的「未发布」下写好本次变更")
    for name in ("Cargo.toml", "Cargo.lock"):
        path = root / name
        text = path.read_text(encoding="utf-8")
        updated = PACKAGE.sub(lambda m: m[0].replace(old, new), text)
        path.write_text(updated, encoding="utf-8", newline="\n")
    log.write_text(before + PENDING + "\n## " + new + "\n" + after, encoding="utf-8", newline="\n")
    return check(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show")
    commands.add_parser("check").add_argument("--tag")
    commands.add_parser("bump").add_argument("version")
    args = parser.parse_args()
    try:
        if args.command == "show":
            print(read_version((ROOT / "Cargo.toml").read_text(encoding="utf-8")), revision(ROOT))
        elif args.command == "bump":
            print(bump(ROOT, args.version))
        else:
            print(check(ROOT, args.tag))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
