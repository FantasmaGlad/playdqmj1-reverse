use std::fs;
use std::path::Path;

use dqmj1_extract::ExtractError;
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
fn files_that_overlap_are_refused_before_anything_is_written() -> TestResult {
    let mut builder = RomBuilder::new().file("big.bin", &vec![7; 0x8000]);
    let scratch = Scratch::new("overlap")?;
    unpack_rom_bytes(&builder.build()?, &scratch.join("once"), WITH_FPK)?;
    fs::remove_dir_all(scratch.join("once"))?;
    for index in 0..300 {
        builder.aliases.push(format!("f{index}"));
    }
    let rom = builder.build()?;
    for (options, copies) in [(WITH_FPK, 2), (UnpackOptions { unpack_fpk: false }, 1)] {
        let refusal = unpack_rom_bytes(&rom, &scratch.join("out"), options);
        assert!(matches!(
            refusal,
            Err(ExtractError::OutputTooLarge(limit)) if limit == copies * rom.len()
        ));
        assert!(scratch.is_empty()?);
    }
    Ok(())
}

#[test]
fn an_archive_whose_members_overlap_is_refused() -> TestResult {
    let mut archive = fpk(&[("a", &vec![1; 0x8000]), ("b", b""), ("c", b""), ("d", b"")])?;
    let first = archive[8 + 32..8 + 40].to_vec();
    for member in 1..4 {
        archive[8 + 40 * member + 32..][..8].copy_from_slice(&first);
    }
    let rom = RomBuilder::new().file("a.map", &archive).build()?;
    let scratch = Scratch::new("overlap-archive")?;
    let refusal = unpack_rom_bytes(&rom, &scratch.join("out"), WITH_FPK);
    assert!(matches!(refusal, Err(ExtractError::OutputTooLarge(_))));
    assert!(scratch.is_empty()?);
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

#[test]
fn a_file_repeated_beyond_the_size_of_the_rom_is_refused() -> TestResult {
    let mut members = vec![("same", &b""[..]); 64];
    let data = vec![1; 0x8000];
    members[0].1 = &data;
    let mut archive = fpk(&members)?;
    let first = archive[8 + 32..8 + 40].to_vec();
    for member in 1..members.len() {
        archive[8 + 40 * member + 32..][..8].copy_from_slice(&first);
    }
    let mut builder = RomBuilder::new().file("a.map", &archive);
    let scratch = Scratch::new("repeated")?;
    let refusal = unpack_rom_bytes(&builder.build()?, &scratch.join("out"), WITH_FPK);
    assert!(matches!(refusal, Err(ExtractError::OutputTooLarge(_))));

    builder.files = vec![("a.map".to_owned(), fpk(&[("same", &data)])?)];
    builder.aliases = vec!["a.map".to_owned(); 64];
    let refusal = unpack_rom_bytes(&builder.build()?, &scratch.join("out"), WITH_FPK);
    assert!(matches!(refusal, Err(ExtractError::OutputTooLarge(_))));
    assert!(scratch.is_empty()?);
    Ok(())
}
