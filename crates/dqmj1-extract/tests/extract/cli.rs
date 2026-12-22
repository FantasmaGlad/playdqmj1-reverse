use std::fs::{self, File};
use std::process::{Command, Output};

use dqmj1_extract::cli::{USAGE, VERSION};
use dqmj1_extract::rom::MAX_ROM_BYTES;

use crate::support::{RomBuilder, Scratch, TestResult};

fn run(args: &[&str]) -> TestResult<Output> {
    let program = env!("CARGO_BIN_EXE_dqmj1-extract");
    Ok(Command::new(program).args(args).output()?)
}

#[test]
fn wrong_arguments_exit_with_2_and_the_usage() -> TestResult {
    let cases: [(&[&str], &str); 13] = [
        (&[], "a command is required"),
        (&["extract"], "unknown command extract"),
        (&["verify"], "<rom.nds> is missing"),
        (&["unpack", "rom.nds"], "<out_dir> is missing"),
        (&["verify", "rom.nds", "out"], "unexpected argument out"),
        (&["tables", "rom.nds"], "<out_dir> is missing"),
        (
            &["tables", "rom.nds", "out", "--unpack-fpk"],
            "--unpack-fpk does not apply to tables",
        ),
        (&["unpack", "rom.nds", "a", "b"], "unexpected argument b"),
        (
            &["unpack", "rom.nds", "out", "--unpack-fpkk"],
            "unknown option --unpack-fpkk",
        ),
        (
            &["unpack", "rom.nds", "out", "--unpack-fpk=1"],
            "unknown option --unpack-fpk=1",
        ),
        (&["--help", "-x"], "unknown option -x"),
        (&["-", "rom.nds"], "unknown option -"),
        (
            &["verify", "rom.nds", "--unpack-fpk"],
            "--unpack-fpk does not apply to verify",
        ),
    ];
    for (args, message) in cases {
        let output = run(args)?;
        assert_eq!(output.status.code(), Some(2), "{args:?}");
        assert!(output.stdout.is_empty(), "{args:?}");
        let expected = format!("error: {message}\n{USAGE}\n");
        assert_eq!(String::from_utf8(output.stderr)?, expected);
    }
    Ok(())
}

#[test]
fn help_and_version_are_answered_everywhere() -> TestResult {
    let help = format!("{USAGE}\n");
    let version = format!("{VERSION}\n");
    let cases: [(&[&str], &str); 6] = [
        (&["--help"], &help),
        (&["-h"], &help),
        (&["unpack", "--help"], &help),
        (&["--version"], &version),
        (&["-V"], &version),
        (&["verify", "--version"], &version),
    ];
    for (args, expected) in cases {
        let output = run(args)?;
        assert!(output.status.success(), "{args:?}");
        assert_eq!(String::from_utf8(output.stdout)?, expected, "{args:?}");
    }
    Ok(())
}

#[test]
fn a_failure_exits_with_1_and_names_the_file() -> TestResult {
    let scratch = Scratch::new("cli")?;
    let path = |name: &str| scratch.join(name).display().to_string();
    fs::write(scratch.join("short.nds"), "short")?;
    File::create(scratch.join("large.nds"))?.set_len(MAX_ROM_BYTES + 1)?;
    fs::write(scratch.join("good.nds"), RomBuilder::new().build()?)?;
    let output = run(&["unpack", &path("good.nds"), &path("out")])?;
    assert!(output.status.success());
    assert!(String::from_utf8(output.stdout)?.starts_with("status=OK\nfiles_written=3\n"));

    let cases = [
        (
            vec!["verify".to_owned(), path("absent.nds")],
            format!("{}: ", path("absent.nds")),
        ),
        (
            vec!["verify".to_owned(), path("short.nds")],
            "invalid ROM: truncated input".to_owned(),
        ),
        (
            vec!["verify".to_owned(), path("large.nds")],
            format!("{}: larger than 536870912 bytes", path("large.nds")),
        ),
        (
            vec!["unpack".to_owned(), path("good.nds"), path("out")],
            format!("{}: not empty", path("out")),
        ),
    ];
    for (args, message) in cases {
        let args: Vec<&str> = args.iter().map(String::as_str).collect();
        let output = run(&args)?;
        assert_eq!(output.status.code(), Some(1), "{args:?}");
        assert!(output.stdout.is_empty(), "{args:?}");
        let stderr = String::from_utf8(output.stderr)?;
        assert!(stderr.starts_with(&format!("error: {message}")), "{stderr}");
    }
    Ok(())
}
