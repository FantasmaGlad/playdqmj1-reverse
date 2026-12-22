use std::fs;

use dqmj1_extract::ExtractError;
use dqmj1_extract::output::discard;
use dqmj1_extract::unpack::{UnpackOptions, unpack_rom_bytes};

use crate::support::{RomBuilder, Scratch, TestResult, fpk, read_tree};

const WITH_FPK: UnpackOptions = UnpackOptions { unpack_fpk: true };

fn refusal(rom: &[u8], scratch: &Scratch) -> TestResult<ExtractError> {
    match unpack_rom_bytes(rom, &scratch.join("out"), WITH_FPK) {
        Ok(report) => Err(format!("accepted: {report:?}").into()),
        Err(err) => Ok(err),
    }
}

#[test]
fn a_directory_that_holds_a_file_is_refused_and_left_alone() -> TestResult {
    let scratch = Scratch::new("not-empty")?;
    fs::create_dir(scratch.join("out"))?;
    fs::write(scratch.join("out").join("stale.bin"), "stale")?;
    let err = refusal(&RomBuilder::new().build()?, &scratch)?;
    assert!(matches!(err, ExtractError::OutputNotEmpty(path) if path == scratch.join("out")));
    assert_eq!(read_tree(&scratch.join(""))?.len(), 1);
    Ok(())
}

#[test]
fn a_file_in_place_of_the_directory_is_refused() -> TestResult {
    let scratch = Scratch::new("file")?;
    fs::write(scratch.join("out"), "file")?;
    let err = refusal(&RomBuilder::new().build()?, &scratch)?;
    assert!(matches!(err, ExtractError::Io { path, .. } if path == scratch.join("out")));
    assert_eq!(fs::read(scratch.join("out"))?, b"file");
    Ok(())
}

#[test]
fn a_target_without_a_name_is_refused() -> TestResult {
    let rom = RomBuilder::new().build()?;
    let scratch = Scratch::new("unnamed")?;
    let result = unpack_rom_bytes(&rom, &scratch.join(".."), WITH_FPK);
    assert!(matches!(result, Err(ExtractError::OutputUnnamed(_))));
    assert!(scratch.is_empty()?);
    Ok(())
}

#[test]
fn an_empty_or_absent_directory_is_filled_without_leftover() -> TestResult {
    let rom = RomBuilder::new().build()?;
    let scratch = Scratch::new("vacant")?;
    fs::create_dir(scratch.join("empty"))?;
    unpack_rom_bytes(&rom, &scratch.join("empty"), WITH_FPK)?;
    unpack_rom_bytes(&rom, &scratch.join("absent/parent/out"), WITH_FPK)?;
    let tree = read_tree(&scratch.join("empty"))?;
    assert_eq!(tree, read_tree(&scratch.join("absent/parent/out"))?);
    assert_eq!(read_tree(&scratch.join(""))?.len(), 2 * tree.len());
    Ok(())
}

#[test]
fn a_directory_that_cannot_be_removed_is_named() -> TestResult {
    let scratch = Scratch::new("left")?;
    let left = scratch.join("absent");
    let message = discard(
        left.clone(),
        ExtractError::OutputNotEmpty(scratch.join("out")),
    );
    assert!(matches!(&message, ExtractError::LeftBehind { path, .. } if *path == left));
    let expected = format!("not empty; {} could not be removed", left.display());
    assert!(message.to_string().ends_with(&expected));
    Ok(())
}

#[test]
fn hostile_names_write_nothing() -> TestResult {
    for name in ["../../out", "/tmp/out", "..\\out", "C:out", "NUL.bin", ""] {
        let archive = fpk(&[("good", b"good"), (name, b"bad")])?;
        let rom = RomBuilder::new().file("a.map", &archive).build()?;
        let scratch = Scratch::new("hostile")?;
        let err = refusal(&rom, &scratch)?;
        let expected = format!("fpk/a.map/{name}");
        assert!(matches!(err, ExtractError::InvalidPath(path) if path == expected));
        assert!(scratch.is_empty()?, "{name:?}");
    }
    let scratch = Scratch::new("hostile-nitrofs")?;
    let rom = RomBuilder::new().file("con.bin", b"bad").build()?;
    let err = refusal(&rom, &scratch)?;
    assert!(matches!(err, ExtractError::InvalidPath(path) if path == "nitrofs/con.bin"));
    assert!(scratch.is_empty()?);
    Ok(())
}

#[test]
fn different_files_of_one_name_write_nothing() -> TestResult {
    for other in ["name", "NAME"] {
        let archive = fpk(&[("name", b"first"), (other, b"second")])?;
        let rom = RomBuilder::new().file("a.map", &archive).build()?;
        let scratch = Scratch::new("conflict")?;
        let err = refusal(&rom, &scratch)?;
        let expected = format!("fpk/a.map/{other}");
        assert!(matches!(err, ExtractError::Conflict(path) if path == expected));
        assert!(scratch.is_empty()?, "{other:?}");
    }
    Ok(())
}

#[test]
fn a_write_that_fails_midway_leaves_nothing() -> TestResult {
    let archive = fpk(&[("name", b"file"), ("name/below", b"directory")])?;
    let rom = RomBuilder::new().file("a.map", &archive).build()?;
    let scratch = Scratch::new("midway")?;
    let err = refusal(&rom, &scratch)?;
    assert!(matches!(err, ExtractError::Io { .. }), "{err}");
    assert!(scratch.is_empty()?);
    Ok(())
}
