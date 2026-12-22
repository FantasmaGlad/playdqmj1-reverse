use std::path::Path;

use dqmj1_extract::digest::sha256_hex;
use dqmj1_extract::unpack::{UnpackOptions, unpack_rom_bytes};
use dqmj1_extract::verify::verify_rom_bytes;
use playdqmj1_core::nds::Region;

use crate::support::{RomBuilder, Scratch, TestResult, fpk, read_tree};

const WITH_FPK: UnpackOptions = UnpackOptions { unpack_fpk: true };

#[test]
fn sha256_matches_nist_vectors() {
    assert_eq!(
        sha256_hex(b""),
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    );
    assert_eq!(
        sha256_hex(b"abc"),
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    );
}

#[test]
fn unpack_is_byte_deterministic() -> TestResult {
    let archive = fpk(&[("inner.txt", b"inner")])?;
    let rom = RomBuilder::new().file("a.map", &archive).build()?;
    let report = verify_rom_bytes(&rom)?;
    assert_eq!(report.region, Region::Eur);
    assert_eq!(report.nitrofs_files, 2);
    assert_eq!(report.fpk_inner_files, 1);

    let scratch = Scratch::new("deterministic")?;
    let first = unpack_rom_bytes(&rom, &scratch.join("a"), WITH_FPK)?;
    let second = unpack_rom_bytes(&rom, &scratch.join("b"), WITH_FPK)?;
    assert_eq!(first, second);
    assert_eq!(first.files_written, 5);
    let tree = read_tree(&scratch.join("a"))?;
    assert_eq!(tree, read_tree(&scratch.join("b"))?);
    assert_eq!(tree.len(), 6);
    assert_eq!(
        tree.get(Path::new("fpk/a.map/inner.txt"))
            .map(Vec::as_slice),
        Some(b"inner".as_slice())
    );
    Ok(())
}

#[test]
fn the_same_file_twice_in_an_archive_is_written_once() -> TestResult {
    let archive = fpk(&[("same", b"data"), ("same", b"data")])?;
    let rom = RomBuilder::new().file("a.map", &archive).build()?;
    let scratch = Scratch::new("twice")?;
    let report = unpack_rom_bytes(&rom, &scratch.join("out"), WITH_FPK)?;
    assert_eq!(report.files_written, 5);
    Ok(())
}
