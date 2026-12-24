use std::fs;

use dqmj1_link::cartridge::{Cartridge, EUROPEAN_ROM};

use crate::support::{Scratch, TestResult, refusal};
use crate::world::{World, rom};

#[test]
fn a_rom_built_again_is_the_same() -> TestResult {
    let world = World::new("original")?;
    let report = world.run(&["original", "game.nds", "out.nds"])?;
    assert!(
        report.starts_with("status=OK\naction=original\n"),
        "{report}"
    );
    assert_eq!(fs::read(world.scratch.join("out.nds"))?, world.bytes);
    let files = world.scratch.files()?;
    assert_eq!(files, ["game.nds", "map", "out.nds", "tree"]);
    Ok(())
}

#[test]
fn a_rom_filled_otherwise_is_refused() -> TestResult {
    let mut other = rom();
    other.filler = 0;
    let world = World::of("filler", &other)?;
    let reason = refusal(world.run(&["original", "game.nds", "out.nds"]))?;
    assert!(reason.contains("the ROM built again is "), "{reason}");
    assert_eq!(world.scratch.files()?, ["game.nds", "map", "tree"]);
    Ok(())
}

#[test]
fn another_rom_is_refused_before_it_is_read() -> TestResult {
    let world = World::new("another")?;
    let path = world.scratch.join("game.nds");
    let reason = refusal(Cartridge::open(&path, EUROPEAN_ROM))?;
    assert!(
        reason.contains(&format!("this ROM is {}", world.digest)),
        "{reason}"
    );
    fs::write(&path, &world.bytes[..world.bytes.len() - 1])?;
    let reason = refusal(world.run(&["original", "game.nds", "out.nds"]))?;
    assert!(reason.contains("is expected"), "{reason}");
    Ok(())
}

#[test]
fn a_rom_that_lies_about_its_program_is_refused() -> TestResult {
    let scratch = Scratch::new("liar")?;
    let mut sample = rom();
    sample.footer = 0;
    let open = |bytes: &[u8]| -> TestResult<String> {
        let path = scratch.put("liar.nds", bytes)?;
        let digest = dqmj1_extract::digest::sha256_hex(bytes);
        refusal(Cartridge::open(&path, &digest).and_then(|cartridge| cartridge.load()))
    };
    let reason = open(&sample.build()?)?;
    assert!(reason.contains("has no footer"), "{reason}");
    let good = rom().build()?;
    let parameters = 0x4000 + 0x800 + 48;
    for (field, value) in [(0, 0xFF_u8), (4, 0), (8, 0x55), (12, 1), (16, 0)] {
        let mut bytes = good.clone();
        bytes[parameters + field..parameters + field + 4].fill(value);
        let reason = open(&bytes)?;
        assert!(reason.contains("the start parameters"), "{field}: {reason}");
    }
    assert!(open(&good[..0x100])?.contains("outside the ROM"));
    Ok(())
}

#[test]
fn the_rom_is_never_written_over_itself() -> TestResult {
    let world = World::new("itself")?;
    let reason = refusal(world.run(&["original", "game.nds", "game.nds"]))?;
    assert!(reason.contains("over itself"), "{reason}");
    assert_eq!(fs::read(world.scratch.join("game.nds"))?, world.bytes);
    Ok(())
}
