use std::ffi::OsString;
use std::fs;
use std::process::{Command as Process, Output};

use dqmj1_map::cli::{Command, parse};

use crate::builder::RomSample;
use crate::support::{Scratch, TestResult, refusal};

fn parsed(words: &[&str]) -> Result<Command, impl std::error::Error> {
    parse(words.iter().map(OsString::from))
}

fn run(arguments: &[&str]) -> TestResult<Output> {
    Ok(Process::new(env!("CARGO_BIN_EXE_dqmj1-map"))
        .args(arguments)
        .output()?)
}

#[test]
fn commands_take_exactly_their_arguments() -> TestResult {
    let check = parsed(&["check", "map", "--rom", "game.nds"])?;
    let expected = Command::Check {
        map: "map".into(),
        rom: Some("game.nds".into()),
        japan: None,
    };
    assert_eq!(check, expected);
    for (words, reason) in [
        (&[][..], "a command is missing"),
        (&["draw"], "unknown command draw"),
        (
            &["facts", "game.nds"],
            "wrong number of arguments for facts",
        ),
        (
            &["compare", "game.nds"],
            "wrong number of arguments for compare",
        ),
        (&["check", "map", "--rom"], "<rom.nds> is missing"),
        (
            &["check", "map", "--rom", "a", "--rom", "b"],
            "unexpected option --rom",
        ),
        (
            &["facts", "a", "b", "--rom", "c"],
            "--rom does not apply to facts",
        ),
        (&["check", "--all"], "unexpected option --all"),
    ] {
        let found = refusal(parsed(words))?;
        assert!(found.starts_with(reason), "{found}");
    }
    Ok(())
}

#[test]
fn the_tool_writes_a_map_that_it_accepts() -> TestResult {
    let scratch = Scratch::new("tool")?;
    let (rom, map) = (scratch.join("game.nds"), scratch.join("map"));
    fs::write(&rom, RomSample::new().build()?)?;
    let (rom, map) = (rom.display().to_string(), map.display().to_string());
    let facts = run(&["facts", &rom, &map])?;
    assert!(facts.status.success(), "{facts:?}");
    let report = String::from_utf8(facts.stdout)?;
    assert!(report.contains("arm9 functions=1 code=20"), "{report}");
    assert!(report.contains("arm7-main functions=0"), "{report}");
    let check = run(&["check", &map, "--rom", &rom])?;
    assert!(check.status.success(), "{check:?}");
    let report = String::from_utf8(check.stdout)?;
    assert_eq!(report, "status=OK functions=7 notes=0\n");
    let images = scratch.join("images").display().to_string();
    assert!(run(&["images", &rom, &images])?.status.success());
    let layout = fs::read_to_string(scratch.join("images/layout.txt"))?;
    assert!(
        layout.contains("module arm9-itcm 0x01ff8000 4 0\n"),
        "{layout}"
    );
    assert!(layout.contains("entry overlay1 0x02100000\n"), "{layout}");
    Ok(())
}

#[test]
fn a_rom_of_another_region_is_refused() -> TestResult {
    let scratch = Scratch::new("other-region")?;
    let (rom, map) = (scratch.join("game.nds"), scratch.join("map"));
    let mut sample = RomSample::new();
    sample.game_code = *b"AJRJ";
    fs::write(&rom, sample.build()?)?;
    let output = run(&[
        "facts",
        &rom.display().to_string(),
        &map.display().to_string(),
    ])?;
    let reason = String::from_utf8(output.stderr)?;
    assert!(
        reason.contains("region EUR is expected, this one is JPN"),
        "{reason}"
    );
    assert!(!map.exists());
    Ok(())
}

#[test]
fn counterparts_are_never_lost_in_silence() -> TestResult {
    let scratch = Scratch::new("pairs")?;
    let (rom, japan, map) = (
        scratch.join("eur.nds"),
        scratch.join("jpn.nds"),
        scratch.join("map"),
    );
    let mut sample = RomSample::new();
    fs::write(&rom, sample.build()?)?;
    sample.game_code = *b"AJRJ";
    fs::write(&japan, sample.build()?)?;
    let [rom, japan, map] = [rom, japan, map].map(|path| path.display().to_string());
    assert!(
        run(&["facts", &rom, &map, "--jpn", &japan])?
            .status
            .success()
    );
    let facts = scratch.join("map/arm9/facts.json");
    let written = fs::read_to_string(&facts)?;
    assert!(written.contains("\"jpn\""), "{written}");
    let output = run(&["facts", &rom, &map])?;
    assert_eq!(output.status.code(), Some(1));
    let reason = String::from_utf8(output.stderr)?;
    assert!(
        reason.contains("arm9: holds Japanese counterparts, give --jpn"),
        "{reason}"
    );
    assert_eq!(fs::read_to_string(&facts)?, written);
    for options in [&["--jpn", &japan][..], &[]] {
        let check = [&["check", &map, "--rom", &rom][..], options].concat();
        assert!(run(&check)?.status.success());
    }
    Ok(())
}

#[test]
fn the_status_is_written_again_without_the_rom() -> TestResult {
    let scratch = Scratch::new("again")?;
    let rom = scratch.join("game.nds");
    fs::write(&rom, RomSample::new().build()?)?;
    let (rom, map) = (
        rom.display().to_string(),
        scratch.join("map").display().to_string(),
    );
    assert!(run(&["facts", &rom, &map])?.status.success());
    let path = scratch.join("map/status.json");
    let expected = fs::read_to_string(&path)?;
    for stale in [
        expected.replace("\"core_revision\": \"", "\"core_revision\": \"0"),
        String::new(),
    ] {
        fs::write(&path, stale)?;
        assert_eq!(run(&["check", &map])?.status.code(), Some(1));
        assert!(run(&["status", &map])?.status.success());
        assert_eq!(fs::read_to_string(&path)?, expected);
    }
    fs::write(scratch.join("map/arm9/facts.json"), "{}")?;
    assert_eq!(run(&["status", &map])?.status.code(), Some(1));
    Ok(())
}

#[test]
fn a_failure_has_its_exit_status() -> TestResult {
    let scratch = Scratch::new("failure")?;
    let rom = scratch.join("game.nds");
    let mut bytes = RomSample::new().build()?;
    bytes.truncate(bytes.len() - 4);
    fs::write(&rom, bytes)?;
    let rom = rom.display().to_string();
    let map = scratch.join("map").display().to_string();
    assert_eq!(run(&["facts", &rom, &map])?.status.code(), Some(1));
    assert!(!scratch.join("map").exists());
    assert_eq!(run(&["check", &map])?.status.code(), Some(1));
    assert_eq!(run(&["check"])?.status.code(), Some(2));
    assert_eq!(run(&["--version"])?.status.code(), Some(0));
    Ok(())
}
