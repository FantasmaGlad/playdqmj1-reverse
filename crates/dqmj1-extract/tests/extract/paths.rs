use std::path::{Path, PathBuf};

use dqmj1_extract::ExtractError;
use dqmj1_extract::paths::{MAX_COMPONENT_BYTES, MAX_PATH_BYTES, safe_join};

fn is_refused(rel: &str) -> bool {
    matches!(safe_join(Path::new("root"), rel), Err(ExtractError::InvalidPath(path)) if path == rel)
}

#[test]
fn ordinary_names_stay_under_the_root() -> Result<(), ExtractError> {
    let expected = |parts: &[&str]| parts.iter().collect::<PathBuf>();
    let root = Path::new("root");
    assert_eq!(
        safe_join(root, "nitrofs/dwc/utility.bin")?,
        expected(&["root", "nitrofs", "dwc", "utility.bin"])
    );
    for name in [
        "com",
        "com10.bin",
        "console.bin",
        "nul_.bin",
        ".hidden",
        "a b",
    ] {
        assert_eq!(safe_join(root, name)?, expected(&["root", name]));
    }
    Ok(())
}

#[test]
fn absolute_and_outgoing_paths_are_refused() {
    for rel in [
        "/etc/passwd",
        "//host/share",
        "..",
        "../out",
        "a/../../out",
        "a/..",
        ".",
        "./a",
        "a/./b",
    ] {
        assert!(is_refused(rel), "{rel:?}");
    }
}

#[test]
fn empty_names_are_refused() {
    for rel in ["", "a/", "/", "a//b"] {
        assert!(is_refused(rel), "{rel:?}");
    }
}

#[test]
fn separators_and_drives_of_other_systems_are_refused() {
    for rel in [
        "..\\out",
        "a\\b",
        "C:\\out",
        "C:out",
        "a/file:stream",
        "\\\\host",
    ] {
        assert!(is_refused(rel), "{rel:?}");
    }
}

#[test]
fn names_that_windows_cannot_store_are_refused() {
    for rel in [
        "CON",
        "nul",
        "Aux.bin",
        "a/prn.tar.gz",
        "COM1",
        "lpt9.txt",
        "com\u{b9}",
        "conout$",
        "CON .txt",
        "name.",
        "name ",
        "a?",
        "a*",
        "a\"b",
        "<a>",
        "a|b",
        "a\nb",
        "a\u{7f}",
    ] {
        assert!(is_refused(rel), "{rel:?}");
    }
}

#[test]
fn names_and_paths_have_a_length_limit() {
    let longest = "n".repeat(MAX_COMPONENT_BYTES);
    assert!(!is_refused(&longest));
    assert!(is_refused(&format!("{longest}n")));
    let path = "d/".repeat(MAX_PATH_BYTES / 2 - 1) + "ab";
    assert_eq!(path.len(), MAX_PATH_BYTES);
    assert!(!is_refused(&path));
    assert!(is_refused(&format!("{path}c")));
}
