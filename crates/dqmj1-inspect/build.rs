use std::fs;
use std::path::Path;

fn extract_core_rev(lock: &str) -> String {
    let mut in_core = false;
    for line in lock.lines() {
        let trimmed = line.trim();
        if trimmed == "[[package]]" {
            in_core = false;
        } else if trimmed == "name = \"playdqmj1-core\"" {
            in_core = true;
        } else if in_core
            && let Some(rest) = trimmed.strip_prefix("source = \"")
            && let Some(hash_idx) = rest.rfind('#')
        {
            let rev = rest[hash_idx + 1..].trim_end_matches('"');
            if !rev.is_empty() {
                return rev.to_owned();
            }
        }
    }
    "unknown".to_owned()
}

fn main() {
    let lock_path = Path::new("../../Cargo.lock");
    println!("cargo:rerun-if-changed={}", lock_path.display());
    let rev = fs::read_to_string(lock_path)
        .map_or_else(|_| "unknown".to_owned(), |raw| extract_core_rev(&raw));
    println!("cargo:rustc-env=PLAYDQMJ1_CORE_REV={rev}");
}
