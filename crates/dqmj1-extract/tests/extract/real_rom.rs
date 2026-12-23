use std::path::PathBuf;

use dqmj1_extract::tables::{ARM9_BONUS_TABLE, MIND_TABLES, NITROFS_TABLES, write_tables_path};
use dqmj1_extract::unpack::{UnpackOptions, unpack_rom_path};
use dqmj1_extract::verify::verify_rom_path;

use crate::support::{Scratch, TestResult, read_tree};

const EUR_SHA256: &str = "9c6295eb95cdb72618dae45019b3aa02aa926f74368b2f79eaaa0d6e728368a7";
const EUR_MANIFEST_SHA256: &str =
    "20a45316a5b583703234242722e3ac31b43c1ee9a6878f463325ca52a7682390";
const SKILL_BONUS_SHA256: &str = "9b73421d2775c39534421aec747657527408ec3611afcfd205c602e5d2a47e6a";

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
    assert_eq!(first.manifest_sha256, EUR_MANIFEST_SHA256);
    let tree = read_tree(&scratch.join("a"))?;
    assert_eq!(tree.len(), 7_322);
    let mut other = read_tree(&scratch.join("b"))?;
    let differs = |(path, data): (PathBuf, Vec<u8>)| (other.remove(&path)? != data).then_some(path);
    let differing: Vec<_> = tree.into_iter().filter_map(differs).collect();
    assert_eq!((differing, other.len()), (Vec::new(), 0));
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn the_tables_of_the_eur_rom_are_complete_and_identical_twice() -> TestResult {
    let rom = eur_rom()?;
    let scratch = Scratch::new("eur-tables")?;
    let report = write_tables_path(&rom, &scratch.join("a"))?;
    assert_eq!(report, write_tables_path(&rom, &scratch.join("b"))?);
    assert_eq!(report.rom_sha256, EUR_SHA256);
    let mut names: Vec<_> = NITROFS_TABLES.into_iter().chain(MIND_TABLES).collect();
    names.push(ARM9_BONUS_TABLE);
    names.sort_unstable();
    let written = report.files.iter().map(|file| file.name.as_str());
    assert_eq!(written.collect::<Vec<_>>(), names);
    let bonuses = report
        .files
        .iter()
        .find(|file| file.name == ARM9_BONUS_TABLE);
    assert_eq!(
        bonuses.map(|file| (file.size, file.sha256.as_str())),
        Some((24, SKILL_BONUS_SHA256))
    );
    let tree = read_tree(&scratch.join("a"))?;
    assert_eq!(tree.len(), 17);
    assert_eq!(tree, read_tree(&scratch.join("b"))?);
    Ok(())
}
