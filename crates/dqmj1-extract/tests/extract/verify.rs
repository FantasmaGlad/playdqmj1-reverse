use dqmj1_extract::ExtractError;
use dqmj1_extract::unpack::{UnpackOptions, unpack_rom_bytes};
use dqmj1_extract::verify::verify_rom_bytes;
use playdqmj1_core::nds::{NdsError, nds_crc16};

use crate::support::{RomBuilder, Scratch, TestResult, read_tree};

const BANNER_SIZE: usize = 0x840;
const OVERLAY_SIZE: usize = 32;
const OVERLAY_FILE: usize = 24;

fn banner() -> Vec<u8> {
    let mut banner = vec![0; BANNER_SIZE];
    banner[0] = 1;
    let checksum = nds_crc16(&banner[0x20..]);
    banner[2..4].copy_from_slice(&checksum.to_le_bytes());
    banner
}

#[test]
fn a_banner_is_counted_and_a_broken_one_refused() -> TestResult {
    let mut builder = RomBuilder::new();
    assert!(!verify_rom_bytes(&builder.build()?)?.banner_present);
    builder.banner = banner();
    assert!(verify_rom_bytes(&builder.build()?)?.banner_present);
    builder.banner[0x20] ^= 1;
    let refusal = verify_rom_bytes(&builder.build()?);
    assert!(matches!(
        refusal,
        Err(ExtractError::Nds(NdsError::InvalidBannerCrc { .. }))
    ));
    Ok(())
}

#[test]
fn an_overlay_is_written_and_one_without_a_file_refused() -> TestResult {
    let mut builder = RomBuilder::new();
    builder.overlays = vec![0; OVERLAY_SIZE];
    let rom = builder.build()?;
    assert_eq!(verify_rom_bytes(&rom)?.arm9_overlays, 1);
    let scratch = Scratch::new("overlay")?;
    let options = UnpackOptions { unpack_fpk: false };
    unpack_rom_bytes(&rom, &scratch.join("out"), options)?;
    let tree = read_tree(&scratch.join("out"))?;
    let overlay = tree
        .iter()
        .find(|(path, _)| path.ends_with("arm9_overlay_0000.bin"));
    assert_eq!(overlay.map(|(_, data)| data.as_slice()), Some(&b"TEST"[..]));
    builder.overlays[OVERLAY_FILE] = 9;
    let refusal = verify_rom_bytes(&builder.build()?);
    assert!(matches!(
        refusal,
        Err(ExtractError::Nds(NdsError::InvalidFileId {
            file_id: 9,
            ..
        }))
    ));
    Ok(())
}
