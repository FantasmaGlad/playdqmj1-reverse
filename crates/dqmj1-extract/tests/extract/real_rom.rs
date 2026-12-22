use std::path::PathBuf;

use dqmj1_extract::unpack::{UnpackOptions, unpack_rom_path};
use dqmj1_extract::verify::verify_rom_path;

use crate::support::{Scratch, TestResult, read_tree};

const EUR_SHA256: &str = "9c6295eb95cdb72618dae45019b3aa02aa926f74368b2f79eaaa0d6e728368a7";

fn eur_rom() -> TestResult<PathBuf> {
    let path = std::env::var_os("PLAYDQMJ1_ROM_EUR");
    Ok(path
        .ok_or("PLAYDQMJ1_ROM_EUR must hold the path of the EUR ROM")?
        .into())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn the_eur_rom_is_verified() -> TestResult {
    let report = verify_rom_path(&eur_rom()?)?;
    assert_eq!(report.sha256, EUR_SHA256);
    assert_eq!(report.nitrofs_files, 3_845);
    assert_eq!(report.arm9_overlays, 3);
    assert_eq!(report.fpk_archives, 550);
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn two_extractions_of_the_eur_rom_are_identical() -> TestResult {
    let rom = eur_rom()?;
    let options = UnpackOptions { unpack_fpk: true };
    let scratch = Scratch::new("eur-unpack")?;
    let first = unpack_rom_path(&rom, &scratch.join("a"), options)?;
    let second = unpack_rom_path(&rom, &scratch.join("b"), options)?;
    assert_eq!(first, second);
    assert_eq!(first.files_written, 7_321);
    let tree = read_tree(&scratch.join("a"))?;
    assert_eq!(tree.len(), 7_322);
    let mut other = read_tree(&scratch.join("b"))?;
    let differs = |(path, data): (PathBuf, Vec<u8>)| (other.remove(&path)? != data).then_some(path);
    let differing: Vec<_> = tree.into_iter().filter_map(differs).collect();
    assert_eq!((differing, other.len()), (Vec::new(), 0));
    Ok(())
}
