use std::process::Command;

fn git(args: &[&str]) -> Option<String> {
    let output = Command::new("git")
        .env("GIT_OPTIONAL_LOCKS", "0")
        .args(args)
        .output()
        .ok()?;
    output
        .status
        .success()
        .then(|| String::from_utf8_lossy(&output.stdout).trim().to_owned())
}

fn revision() -> Option<String> {
    // An archive unpacked inside another repository must not inherit its revision.
    if !git(&["rev-parse", "--show-prefix"])?.is_empty() {
        return None;
    }
    let mut sha = git(&["rev-parse", "--verify", "HEAD"])?;
    if !matches!(sha.len(), 40 | 64) || !sha.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    if !git(&["status", "--porcelain", "--untracked-files=normal"])?.is_empty() {
        sha.push_str("-dirty");
    }
    Some(sha)
}

fn main() {
    // A commit, git add or a new file may change the stamp without touching Rust sources.
    println!(
        "cargo::rerun-if-changed={}/check-git",
        std::env::var("OUT_DIR").unwrap()
    );
    println!(
        "cargo::rustc-env=NEXT_REVISION={}",
        revision().as_deref().unwrap_or("unknown")
    );
}
