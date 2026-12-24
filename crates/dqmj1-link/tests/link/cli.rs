use std::ffi::OsString;
use std::process::Command as Process;

use dqmj1_link::cli::{Action, parse};
use dqmj1_map::image::Module;

use crate::support::{TestResult, refusal};

fn parsed(line: &str) -> Result<Action, impl std::error::Error> {
    parse(line.split_whitespace().map(OsString::from)).map(|command| command.action)
}

#[test]
fn a_shift_names_its_modules_and_its_distance() -> TestResult {
    let action = parsed("shift a t b --map m --module overlay1 --module arm9 --by 620 --partial")?;
    let Action::Module {
        modules,
        by,
        partial,
        ..
    } = action
    else {
        return Err("another action".into());
    };
    assert_eq!(
        modules.into_iter().collect::<Vec<_>>(),
        [Module::Arm9, Module::Overlay1]
    );
    assert_eq!((by, partial), (Some(620), true));
    Ok(())
}

#[test]
fn wrong_arguments_are_refused() -> TestResult {
    for (line, expected) in [
        ("", "a command is missing"),
        ("draw", "unknown command draw"),
        ("original a", "wrong number of arguments for original"),
        ("original a b --map m", "--map does not apply to original"),
        ("hybrid a t b", "hybrid needs --map"),
        ("hybrid a t b --map", "--map needs a value"),
        ("hybrid a t b --map m --map n", "--map is given twice"),
        (
            "hybrid a t b --map m --partial",
            "--partial does not apply to hybrid",
        ),
        ("module a t b --map m", "module needs --module"),
        (
            "module a t b --map m --module overlay1 --by 4",
            "--by does not apply to module",
        ),
        (
            "module a t b --map m --module overlay3",
            "--module does not accept overlay3",
        ),
        (
            "module a t b --map m --module arm7",
            "--module does not accept arm7",
        ),
        (
            "module a t b --map m --module arm9 --module arm9",
            "--module is given twice",
        ),
        ("shift a t b --map m --module overlay1", "shift needs --by"),
        (
            "shift a t b --map m --module overlay1 --by 0",
            "--by does not accept 0",
        ),
        (
            "shift a t b --map m --module overlay1 --by 6",
            "--by does not accept 6",
        ),
        (
            "shift a t b --map m --module overlay1 --by -4",
            "--by does not accept -4",
        ),
        ("data a t", "data needs --map"),
        (
            "data a t --map m --witness",
            "--witness does not apply to data",
        ),
        (
            "hybrid a t b --map m --witness=1x",
            "--witness does not accept 1x",
        ),
        (
            "hybrid a t b --map m --witness=@",
            "--witness does not accept @",
        ),
        (
            "hybrid a t b --map m --witness --witness=a",
            "--witness is given twice",
        ),
        ("hybrid a t b --map m --quick", "unexpected option --quick"),
    ] {
        let reason = refusal(parsed(line))?;
        assert!(reason.starts_with(expected), "{line}: {reason}");
    }
    Ok(())
}

#[test]
fn the_tool_answers_with_its_exit_status() -> TestResult {
    let run = |words: &[&str]| {
        Process::new(env!("CARGO_BIN_EXE_dqmj1-link"))
            .args(words)
            .output()
    };
    assert_eq!(run(&["--help"])?.status.code(), Some(0));
    assert!(run(&["--version"])?.stdout.starts_with(b"dqmj1-link "));
    let refused = run(&["original", "absent.nds", "out.nds"])?;
    assert_eq!(refused.status.code(), Some(1));
    assert!(refused.stderr.starts_with(b"error: absent.nds: "));
    assert_eq!(refused.stdout, b"");
    assert_eq!(run(&["original"])?.status.code(), Some(2));
    Ok(())
}
