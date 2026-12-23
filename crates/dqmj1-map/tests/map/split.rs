use dqmj1_map::decode::Mode;
use dqmj1_map::image::{Module, split};
use dqmj1_map::survey::survey_rom;
use playdqmj1_core::nds::Rom;

use crate::assembly::{RETURN, bytes};
use crate::builder::{ARM7, ARM9, DTCM, ITCM, OVERLAY, RomSample, WRAM, processor};
use crate::support::{TestResult, refusal};

fn refused(change: impl FnOnce(&mut RomSample)) -> TestResult<String> {
    let mut sample = RomSample::new();
    change(&mut sample);
    let rom = sample.build()?;
    refusal(survey_rom(&Rom::parse(&rom)?))
}

#[test]
fn every_module_is_placed_where_it_runs() -> TestResult {
    let rom = RomSample::new().build()?;
    let images = split(&Rom::parse(&rom)?)?;
    let found: Vec<_> = images
        .iter()
        .map(|image| (image.module, image.address, image.size(), image.zeroed))
        .collect();
    let expected = [
        (Module::Arm9, ARM9, 0x82C, 0x100),
        (Module::Arm9Itcm, ITCM, 4, 0),
        (Module::Arm9Dtcm, DTCM, 8, 8),
        (Module::Overlay0, OVERLAY, 12, 16),
        (Module::Overlay1, OVERLAY, 12, 16),
        (Module::Overlay2, OVERLAY, 12, 16),
        (Module::Arm7, ARM7, 36, 0x100),
        (Module::Arm7Wram, WRAM, 4, 0),
        (Module::Arm7Main, DTCM, 4, 0),
    ];
    assert_eq!(found, expected);
    Ok(())
}

#[test]
fn a_rom_without_single_start_parameters_is_refused() -> TestResult {
    let absent = refused(|rom| rom.arm9 = bytes(&[RETURN; 0x400]))?;
    assert!(absent.contains("start parameters of Arm9"), "{absent}");
    let cut = refused(|rom| rom.arm7.truncate(20))?;
    assert!(cut.contains("start parameters of Arm7"), "{cut}");
    let empty = refused(|rom| rom.arm7.clear())?;
    assert!(empty.contains("start parameters of Arm7"), "{empty}");
    let twice = refused(|rom| {
        let parameters: Vec<u8> = rom.arm9[0x814..0x828].to_vec();
        rom.arm9[0x100..0x114].copy_from_slice(&parameters);
    })?;
    assert!(twice.contains("absent or ambiguous"), "{twice}");
    Ok(())
}

#[test]
fn a_copy_to_an_unknown_address_is_refused() -> TestResult {
    let copies = [(0x0300_0000, vec![RETURN], 0)];
    let reason = refused(|rom| rom.arm7 = processor(ARM7, &[RETURN], &copies))?;
    assert!(reason.contains("unknown address 0x03000000"), "{reason}");
    Ok(())
}

#[test]
fn two_modules_never_share_their_memory() -> TestResult {
    let copies = [(WRAM, vec![RETURN], 0), (WRAM, vec![RETURN], 0)];
    let reason = refused(|rom| rom.arm7 = processor(ARM7, &[RETURN], &copies))?;
    assert!(reason.contains("overlap in memory"), "{reason}");
    let beyond = [(DTCM, vec![RETURN], u32::MAX)];
    let reason = refused(|rom| rom.arm7 = processor(ARM7, &[RETURN], &beyond))?;
    assert!(reason.contains("beyond the address space"), "{reason}");
    Ok(())
}

#[test]
fn the_zeroed_memory_of_a_module_belongs_to_it() -> TestResult {
    let copies = [(WRAM, vec![RETURN], 0), (DTCM, vec![RETURN], WRAM - DTCM)];
    let reason = refused(|rom| rom.arm7 = processor(ARM7, &[RETURN], &copies))?;
    assert!(reason.contains("overlap in memory"), "{reason}");
    Ok(())
}

#[test]
fn an_initializer_may_be_a_thumb_function() -> TestResult {
    let mut sample = RomSample::new();
    sample.overlays[1].code = vec![0xBD00_B500, 0, OVERLAY + 1];
    let rom = sample.build()?;
    let survey = survey_rom(&Rom::parse(&rom)?)?;
    let territory = &survey.territories[4];
    assert!(territory.starts_at(OVERLAY, Mode::Thumb));
    Ok(())
}

#[test]
fn damaged_code_does_not_keep_the_search_busy() -> TestResult {
    let mut resident = vec![0; 0x200];
    resident.extend([0xFA00_0001, 0xEB00_0003, 0xE12F_FF10, 0xE25E_F004]);
    let copies = [(ITCM, vec![RETURN], 0), (DTCM, vec![7, 8], 8)];
    let reason = refused(|rom| rom.arm9 = processor(ARM9, &resident, &copies))?;
    assert!(reason.contains("is no function"), "{reason}");
    Ok(())
}

#[test]
fn an_unreadable_overlay_is_refused() -> TestResult {
    let compressed = refused(|rom| rom.overlays[1].flags = 0x0100_0000)?;
    assert!(
        compressed.contains("overlay 1 is compressed"),
        "{compressed}"
    );
    let short = refused(|rom| rom.overlays[2].announced = 16)?;
    assert!(short.contains("overlay 2"), "{short}");
    let unknown = refused(|rom| rom.overlays[0].id = 9)?;
    assert!(unknown.contains("overlay 9"), "{unknown}");
    let twice = refused(|rom| rom.overlays[0].id = 1)?;
    assert!(twice.contains("overlap"), "{twice}");
    let outside = refused(|rom| rom.overlays[0].initializers.1 = OVERLAY + 0x100)?;
    assert!(outside.contains("overlay 0"), "{outside}");
    Ok(())
}

#[test]
fn a_function_that_does_not_decode_is_refused() -> TestResult {
    let reason = refused(|rom| rom.overlays[1].code[1] = 0xFFFF_FFFF)?;
    let expected = "overlay1: 0x02100000 is no function: 0x02100004 holds no instruction";
    assert!(reason.contains(expected), "{reason}");
    let reason = refused(|rom| rom.overlays[2].code[1] = 0x909F_F100)?;
    assert!(reason.contains("overlay2"), "{reason}");
    Ok(())
}

#[test]
fn an_entry_point_outside_its_module_is_refused() -> TestResult {
    let reason = refused(|rom| rom.arm9_entry = 0x0800_0000)?;
    assert!(reason.contains("0x08000000 is outside arm9"), "{reason}");
    let reason = refused(|rom| rom.overlays[0].code[2] = 0x0300_0000)?;
    assert!(
        reason.contains("0x03000000 is outside overlay0"),
        "{reason}"
    );
    Ok(())
}
