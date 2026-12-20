use std::time::{SystemTime, UNIX_EPOCH};

use dqmj1_extract::ExtractError;
use dqmj1_extract::sha256::sha256_hex;
use dqmj1_extract::unpack::{UnpackOptions, unpack_rom_bytes};
use dqmj1_extract::verify::{verify_rom_bytes, verify_rom_path};
use playdqmj1_core::nds::{Region, nds_crc16};

fn build_test_rom() -> Vec<u8> {
    let mut rom = vec![0u8; 0x2000];
    rom[0x000..0x009].copy_from_slice(b"DQM:JOKER");
    rom[0x00C..0x010].copy_from_slice(b"AJRP");
    rom[0x010..0x012].copy_from_slice(b"GD");
    rom[0x020..0x024].copy_from_slice(&0x0400u32.to_le_bytes());
    rom[0x02C..0x030].copy_from_slice(&0x0040u32.to_le_bytes());
    rom[0x030..0x034].copy_from_slice(&0x0500u32.to_le_bytes());
    rom[0x03C..0x040].copy_from_slice(&0x0040u32.to_le_bytes());
    rom[0x040..0x044].copy_from_slice(&0x0600u32.to_le_bytes());
    rom[0x044..0x048].copy_from_slice(&0x0040u32.to_le_bytes());
    rom[0x048..0x04C].copy_from_slice(&0x0700u32.to_le_bytes());
    rom[0x04C..0x050].copy_from_slice(&0x0008u32.to_le_bytes());

    let logo_crc = nds_crc16(&rom[0x0C0..0x15C]);
    rom[0x15C..0x15E].copy_from_slice(&logo_crc.to_le_bytes());
    let header_crc = nds_crc16(&rom[0x000..0x15E]);
    rom[0x15E..0x160].copy_from_slice(&header_crc.to_le_bytes());

    rom[0x0600..0x0604].copy_from_slice(&8u32.to_le_bytes());
    rom[0x0604..0x0606].copy_from_slice(&0u16.to_le_bytes());
    rom[0x0606..0x0608].copy_from_slice(&1u16.to_le_bytes());
    rom[0x0608] = 5;
    rom[0x0609..0x060E].copy_from_slice(b"t.bin");
    rom[0x060E] = 0;

    rom[0x0700..0x0704].copy_from_slice(&0x0800u32.to_le_bytes());
    rom[0x0704..0x0708].copy_from_slice(&0x0804u32.to_le_bytes());
    rom[0x0800..0x0804].copy_from_slice(b"TEST");
    rom
}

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
fn unpack_is_byte_deterministic() -> Result<(), ExtractError> {
    let rom = build_test_rom();
    let report = verify_rom_bytes(&rom)?;
    assert_eq!(report.region, Region::Eur);
    assert_eq!(report.nitrofs_files, 1);

    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos());
    let base = std::env::temp_dir().join(format!("dqmj1_extract_test_{stamp}"));
    let dir_a = base.join("a");
    let dir_b = base.join("b");
    let r_a = unpack_rom_bytes(&rom, &dir_a, UnpackOptions { unpack_fpk: true })?;
    let r_b = unpack_rom_bytes(&rom, &dir_b, UnpackOptions { unpack_fpk: true })?;
    assert_eq!(r_a, r_b);
    let _ = std::fs::remove_dir_all(&base);
    Ok(())
}

#[test]
fn verifies_real_eur_rom_when_present() -> Result<(), ExtractError> {
    let path = std::path::Path::new("../../../roms/eur/dqmj1-eur.nds");
    if !path.is_file() {
        return Ok(());
    }
    let report = verify_rom_path(path)?;
    assert_eq!(
        report.sha256,
        "9c6295eb95cdb72618dae45019b3aa02aa926f74368b2f79eaaa0d6e728368a7"
    );
    assert_eq!(report.nitrofs_files, 3_845);
    assert_eq!(report.arm9_overlays, 3);
    assert_eq!(report.fpk_archives, 550);
    Ok(())
}
