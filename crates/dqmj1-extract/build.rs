use std::path::Path;
use std::process::Command;

const ROOT: &str = "../..";
const PREFIX: &str = "crates/dqmj1-extract/";
const SOURCES: [&str; 4] = [
    "Cargo.lock",
    "Cargo.toml",
    "rust-toolchain.toml",
    "crates/dqmj1-extract",
];

fn git(args: &[&str]) -> Option<String> {
    let output = Command::new("git")
        .args(["--no-optional-locks", "-C", ROOT])
        .args(args)
        .output()
        .ok()?;
    let text = String::from_utf8(output.stdout).ok()?;
    output.status.success().then(|| text.trim().to_owned())
}

fn revision() -> Option<String> {
    git(&["ls-files", "--error-unmatch", "--", PREFIX])?;
    git(&["rev-parse", "--show-prefix"])?
        .is_empty()
        .then_some(())?;
    let commit = git(&["rev-parse", "--short=7", "HEAD"])?;
    let mut status = vec!["status", "--porcelain", "--untracked-files=no", "--"];
    status.extend(SOURCES);
    let modified = if git(&status)?.is_empty() {
        ""
    } else {
        "-modified"
    };
    Some(commit + modified)
}

fn main() {
    for source in SOURCES {
        println!("cargo:rerun-if-changed={ROOT}/{source}");
    }
    for name in ["HEAD", "logs/HEAD"] {
        if let Some(path) = git(&["rev-parse", "--git-path", name])
            && Path::new(ROOT).join(&path).exists()
        {
            println!(
                "cargo:rerun-if-changed={}",
                Path::new(ROOT).join(path).display()
            );
        }
    }
    let revision = revision().unwrap_or_else(|| "unknown".to_owned());
    println!("cargo:rustc-env=DQMJ1_EXTRACT_REVISION={revision}");
}
