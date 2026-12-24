use std::ffi::OsString;
use std::process::Command as Process;

use dqmj1_link::cli::{Action, parse};

use crate::support::{TestResult, refusal};

fn parsed(line: &str) -> Result<Action, impl std::error::Error> {
    parse(line.split_whitespace().map(OsString::from)).map(|command| command.action)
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
        ("hybrid a t --map m", "wrong number of arguments for hybrid"),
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
