use dqmj1_map::status::core_revision;

const REVISION: &str = "0123456789abcdef0123456789abcdef01234567";

#[test]
fn the_revision_is_the_one_the_lock_file_pins() {
    let lock = |name: &str, source: &str| {
        format!(
            "[[package]]\nname = \"other\"\nsource = \"git+x#{}\"\n\n\
             [[package]]\nname = \"{name}\"\nversion = \"0.1.0\"\nsource = \"{source}\"\n",
            "f".repeat(40)
        )
    };
    let pinned = format!("git+https://example.invalid/core?rev={REVISION}#{REVISION}");
    assert_eq!(
        core_revision(&lock("playdqmj1-core", &pinned)),
        Some(REVISION)
    );
    assert_eq!(core_revision(&lock("playdqmj1-core", "registry")), None);
    assert_eq!(core_revision(&lock("playdqmj1-core", "git+x#0123")), None);
    assert_eq!(core_revision(&lock("playdqmj1-sim", &pinned)), None);
}
