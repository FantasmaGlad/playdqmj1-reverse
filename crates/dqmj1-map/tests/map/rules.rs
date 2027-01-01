use std::fs;
use std::path::PathBuf;
use std::process::Command as Process;

use dqmj1_map::files::notes_path;
use dqmj1_map::image::Module;
use dqmj1_map::json::{Value, parse};

use crate::support::{TestResult, repository_map};

const CORE: &str = "{\"name\":\"playdqmj1-core\",\"version\":";
const MANIFEST: &str = "\"manifest_path\":\"";
const KINDS: [&str; 6] = ["fn", "struct", "enum", "trait", "const", "type"];

fn cargo(arguments: &[&str]) -> TestResult<String> {
    let output = Process::new(env!("CARGO"))
        .args(arguments)
        .current_dir(env!("CARGO_MANIFEST_DIR"))
        .output()?;
    if !output.status.success() {
        let cause = String::from_utf8_lossy(&output.stderr);
        return Err(format!("cargo {}: {cause}", arguments.join(" ")).into());
    }
    Ok(String::from_utf8(output.stdout)?)
}

fn core() -> TestResult<PathBuf> {
    let version = cargo(&["-vV"])?;
    let mut hosts = version
        .lines()
        .filter_map(|line| line.strip_prefix("host: "));
    let host = hosts.next().ok_or("no host")?;
    let options = "metadata --format-version 1 --locked --offline --filter-platform";
    let arguments: Vec<&str> = options.split(' ').chain([host]).collect();
    let metadata = cargo(&arguments)?;
    let (_, core) = metadata.split_once(CORE).ok_or("no core")?;
    let (_, manifest) = core.split_once(MANIFEST).ok_or("no manifest")?;
    let (manifest, _) = manifest.split_once('"').ok_or("no path")?;
    let manifest = PathBuf::from(manifest.replace(r"\\", r"\"));
    let root = manifest.ancestors().nth(3).ok_or("no root")?;
    Ok(root.to_path_buf())
}

fn defines(source: &str, name: &str) -> bool {
    source.lines().any(|line| {
        let words: Vec<&str> = line
            .split(|letter: char| !letter.is_ascii_alphanumeric() && letter != '_')
            .collect();
        let mut pairs = words.array_windows::<2>();
        pairs.any(|[kind, found]| KINDS.contains(kind) && *found == name)
    })
}

#[test]
fn a_cargo_command_that_fails_gives_its_own_cause() -> TestResult {
    let refused = cargo(&["metadata", "--manifest-path", "absent/Cargo.toml"]);
    let cause = refused.err().ok_or("nothing is refused")?.to_string();
    assert!(
        cause.contains("absent/Cargo.toml` does not exist"),
        "{cause}"
    );
    Ok(())
}

#[test]
fn every_rule_that_a_note_names_is_in_the_pinned_core() -> TestResult {
    let core = core()?;
    let mut count = 0;
    for module in Module::ALL {
        let path = notes_path(&repository_map(), module);
        if !fs::exists(&path)? {
            continue;
        }
        let notes = parse(&fs::read_to_string(&path)?)?;
        let notes = notes.get("entries").and_then(Value::as_list);
        for note in notes.ok_or("no entries")? {
            let Some(rule) = note.get("core").and_then(Value::as_text) else {
                continue;
            };
            let (file, names) = rule.split_once("::").ok_or("no name")?;
            let source =
                fs::read_to_string(core.join(file)).map_err(|err| format!("{rule}: {err}"))?;
            for name in names.split("::") {
                assert!(defines(&source, name), "{rule} is not in the core");
            }
            count += 1;
        }
    }
    assert!(count >= 100, "{count} rules only");
    Ok(())
}
