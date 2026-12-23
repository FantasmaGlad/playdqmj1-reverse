use std::fs;
use std::path::Path;

use dqmj1_extract::ExtractError;
use dqmj1_extract::digest::sha256_hex;
use dqmj1_extract::unpack::{MANIFEST, UnpackOptions, unpack_rom_bytes};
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

fn overlay(id: u8) -> [u8; 32] {
    let mut entry = [0; 32];
    entry[0] = id;
    entry[24] = id + 1;
    entry
}

#[test]
fn every_byte_of_the_rom_is_written_under_its_name() -> TestResult {
    let archive = fpk(&[("a.txt", b"inner a"), ("b.txt", b"other inner b")])?;
    let mut builder = RomBuilder::new()
        .file("o0", b"overlay")
        .file("o1", b"overlay one")
        .file("o2", b"the overlay two")
        .file("m.fpk", &archive);
    builder.overlays = [0, 1, 2].map(overlay).concat();
    let expected: [(&str, &[u8]); 12] = [
        ("arm7.bin", b"arm7 code"),
        ("arm9.bin", b"arm9 code"),
        ("fpk/m.fpk/a.txt", b"inner a"),
        ("fpk/m.fpk/b.txt", b"other inner b"),
        ("nitrofs/m.fpk", &archive),
        ("nitrofs/o0", b"overlay"),
        ("nitrofs/o1", b"overlay one"),
        ("nitrofs/o2", b"the overlay two"),
        ("nitrofs/t.bin", b"TEST"),
        ("overlays/arm9_overlay_0000.bin", b"overlay"),
        ("overlays/arm9_overlay_0001.bin", b"overlay one"),
        ("overlays/arm9_overlay_0002.bin", b"the overlay two"),
    ];
    let scratch = Scratch::new("content")?;
    let report = unpack_rom_bytes(&builder.build()?, &scratch.join("out"), WITH_FPK)?;
    let mut tree = read_tree(&scratch.join("out"))?;
    let manifest = tree.remove(Path::new(MANIFEST)).ok_or("manifest")?;
    let written = tree.iter().map(|(path, data)| (path.as_path(), &data[..]));
    let wanted = expected.map(|(path, data)| (Path::new(path), data));
    assert_eq!(written.collect::<Vec<_>>(), wanted);
    let lines = expected.map(|(path, data)| {
        let digest = sha256_hex(data);
        format!("{digest}\t{}\t{path}\n", data.len())
    });
    assert_eq!(String::from_utf8(manifest)?, lines.concat());
    assert_eq!(
        report.manifest_sha256,
        sha256_hex(lines.concat().as_bytes())
    );
    assert_eq!(report.files_written, expected.len());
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
