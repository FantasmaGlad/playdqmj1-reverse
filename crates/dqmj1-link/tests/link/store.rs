use std::fs;
use std::path::PathBuf;

use dqmj1_extract::digest::sha256_hex;
use dqmj1_link::LinkError;
use dqmj1_link::cartridge::Cartridge;
use dqmj1_link::chart::Chart;
use dqmj1_link::memory::{Memory, Region};
use dqmj1_link::output::Staged;
use dqmj1_map::image::Module;
use playdqmj1_core::nds::nds_crc16;

use crate::rom::{ARM9, ENTRY, ITCM, OVERLAY};
use crate::support::{TestResult, refusal, refuses};
use crate::world::{FIRST, VALUE, World};

const PARAMETERS: u32 = ENTRY + 0x30;

type Edit<'a> = &'a dyn Fn(&mut Vec<u8>);

fn number(bytes: &[u8], at: usize) -> TestResult<usize> {
    let field = bytes.get(at..).and_then(|rest| rest.first_chunk());
    Ok(u32::from_le_bytes(*field.ok_or("cut")?) as usize)
}

fn change(bytes: &mut [u8], at: usize, value: u32) {
    bytes[at..at + 4].copy_from_slice(&value.to_le_bytes());
    let sum = nds_crc16(&bytes[..0x15E]);
    bytes[0x15E..0x160].copy_from_slice(&sum.to_le_bytes());
}

fn open(world: &World) -> Result<Cartridge, LinkError> {
    Cartridge::open(&world.scratch.join("game.nds"), &world.digest)
}

fn store(world: &World, edit: impl Fn(&mut Memory)) -> TestResult<Result<PathBuf, LinkError>> {
    let cartridge = open(world)?;
    let (startup, mut memory) = cartridge.load()?;
    edit(&mut memory);
    startup.retarget(&mut memory)?;
    let out = world.scratch.join("out.nds");
    let changes = match cartridge.changes(&startup, &memory) {
        Ok(changes) => changes,
        Err(err) => return Ok(Err(err)),
    };
    let mut staged = Staged::new(&out)?;
    let digest = match cartridge.store(&changes, &mut staged) {
        Ok(digest) => digest,
        Err(err) => return Ok(Err(err)),
    };
    staged.publish()?;
    assert_eq!(sha256_hex(&fs::read(&out)?), digest);
    let (_, found) = world.load_from("out.nds")?;
    assert_eq!(found, memory);
    Ok(Ok(out))
}

#[test]
fn a_longer_program_moves_every_part_after_it() -> TestResult {
    let world = World::new("longer")?;
    let out = store(&world, |memory| {
        memory.extend(Module::Arm9Itcm, ITCM + 0x1404);
    })??;
    let (old, new) = (&world.bytes, &fs::read(out)?);
    assert_eq!(new.len(), old.len());
    assert_eq!(number(new, 0x2C)?, number(old, 0x2C)? + 0x1400);
    assert_eq!(number(new, 0x20)?, number(old, 0x20)?);
    for field in [0x30, 0x40, 0x48, 0x50, 0x68, 0x80] {
        assert_eq!(
            number(new, field)?,
            number(old, field)? + 0x1400,
            "{field:#x}"
        );
    }
    let (from, to) = (number(old, 0x48)?, number(new, 0x48)?);
    for bound in (0..32).step_by(4) {
        assert_eq!(
            number(new, to + bound)?,
            number(old, from + bound)? + 0x1400
        );
    }
    let file = number(new, to + 24)?..number(new, to + 28)?;
    assert_eq!(new[file.clone()], [0xA5; 0x333]);
    assert_eq!((file.end, new[file.end]), (number(new, 0x80)?, 0xFF));
    let sum = nds_crc16(&new[..0x15E]).to_le_bytes();
    assert_eq!(new[0x15E..0x160], sum);
    Ok(())
}

#[test]
fn a_rom_that_could_not_start_is_refused() -> TestResult {
    let world = World::new("start")?;
    let cartridge = open(&world)?;
    let (startup, original) = cartridge.load()?;
    let mut memory = original.clone();
    memory.extend(Module::Arm9Itcm, ITCM + 0x31);
    assert_eq!(
        memory.region(Module::Arm9Itcm).map(Region::size),
        Some(0x34)
    );
    refuses(
        cartridge.changes(&startup, &memory),
        "the start parameters of the ARM9",
    )?;
    let mut memory = original.clone();
    memory.extend(Module::Overlay1, OVERLAY + 0x200);
    refuses(
        cartridge.changes(&startup, &memory),
        "overlay 1 changes its size",
    )?;
    let mut memory = original.clone();
    memory.write(
        Module::Arm9,
        PARAMETERS + 16,
        &(ENTRY + 0x100).to_le_bytes(),
    )?;
    refuses(
        cartridge.changes(&startup, &memory),
        "would start with another memory",
    )?;
    let mut memory = original;
    memory.extend(Module::Arm9Itcm, ITCM + 0x1E000);
    startup.retarget(&mut memory)?;
    let changes = cartridge.changes(&startup, &memory)?;
    let stored = cartridge.store(&changes, &mut Staged::new(&world.scratch.join("out.nds"))?);
    refuses(stored, "do not fit in a cartridge")?;
    Ok(())
}

#[test]
fn a_program_without_blocks_is_refused() -> TestResult {
    let world = World::new("blocks")?;
    let mut bytes = world.bytes.clone();
    let field = number(&bytes, 0x20)? + usize::try_from(PARAMETERS - ARM9)?;
    let end = bytes[field + 4..field + 8].to_vec();
    for word in [0, 8, 12, 16] {
        bytes[field + word..field + word + 4].copy_from_slice(&end);
    }
    let path = world.scratch.put("blocks.nds", &bytes)?;
    let opened = Cartridge::open(&path, &sha256_hex(&bytes))?;
    refuses(opened.load(), "the start parameters of the ARM9")
}

#[test]
fn a_rom_that_changes_while_it_is_read_is_refused() -> TestResult {
    let world = World::new("race")?;
    let cartridge = open(&world)?;
    let (startup, memory) = cartridge.load()?;
    let changes = cartridge.changes(&startup, &memory)?;
    let mut other = world.bytes.clone();
    let used = number(&other, 0x80)?;
    other[used - 1] ^= 1;
    fs::write(world.scratch.join("game.nds"), &other)?;
    let stored = cartridge.store(&changes, &mut Staged::new(&world.scratch.join("out.nds"))?);
    refuses(stored, "changed while it was read")?;
    Ok(())
}

#[test]
fn a_rom_of_another_shape_is_refused() -> TestResult {
    let world = World::new("shape")?;
    let table = number(&world.bytes, 0x50)?;
    let compressed = |bytes: &mut Vec<u8>| bytes[table + 31] = 1;
    let apart = |bytes: &mut Vec<u8>| change(bytes, 0x84, 0x200);
    let overlays = |bytes: &mut Vec<u8>| {
        change(bytes, 0x58, u32::try_from(table).unwrap_or(0));
        change(bytes, 0x5C, 32);
    };
    let edits: [(Edit<'_>, &str); 3] = [
        (&compressed, "overlay 0 is unreadable"),
        (&apart, "do not follow each other"),
        (&overlays, "the ARM7 has overlays"),
    ];
    for (edit, expected) in edits {
        let mut bytes = world.bytes.clone();
        edit(&mut bytes);
        let path = world.scratch.put("shape.nds", &bytes)?;
        let opened = Cartridge::open(&path, &sha256_hex(&bytes));
        refuses(opened.and_then(|cartridge| cartridge.load()), expected)?;
    }
    let large = world.scratch.join("large.nds");
    fs::File::create(&large)?.set_len(512 * 1024 * 1024 + 1)?;
    refuses(Cartridge::open(&large, ""), "too large")?;
    Ok(())
}

#[cfg(unix)]
#[test]
fn a_source_without_end_is_refused() -> TestResult {
    let opened = Cartridge::open(std::path::Path::new("/dev/zero"), "");
    refuses(opened, "longer than its announced size")?;
    Ok(())
}

#[test]
fn an_output_is_written_beside_its_place() -> TestResult {
    let world = World::new("beside")?;
    let name = format!(".out.partial-{}.nds", std::process::id());
    world.scratch.put(&name, "kept")?;
    refusal(world.run(&["original", "game.nds", "out.nds"]))?;
    assert_eq!(fs::read(world.scratch.join(&name))?, b"kept");
    fs::remove_file(world.scratch.join(&name))?;
    let report = world.run(&["original", "game.nds", "out.nds", "--json"])?;
    assert!(report.starts_with("{\"status\": \"OK\""), "{report}");
    assert!(world.run(&["--help"])?.contains("replaced"));
    Ok(())
}

#[test]
fn memory_keeps_its_shape() -> TestResult {
    let world = World::new("shape-memory")?;
    let (_, mut memory) = world.load()?;
    let before = memory.clone();
    memory.extend(Module::Overlay1, OVERLAY + 4);
    assert_eq!(memory, before);
    let region = |address| Region {
        address,
        bytes: vec![0; 4],
        zeroed: 0,
    };
    refuses(memory.insert(Module::Arm7, region(2)), "arm7 is unreadable")?;
    memory.insert(Module::Arm7, region(0x0238_0000))?;
    let reason = refusal(world.chart(&memory))?;
    assert_eq!(reason, "1 refusal\narm7 is not in the map");
    Ok(())
}

#[test]
fn the_chart_tells_a_function_by_its_mode() -> TestResult {
    let world = World::new("mode")?;
    let (_, memory) = world.load()?;
    let chart: Chart = world.chart(&memory)?;
    let known: Vec<_> = chart.starting_at(Module::Arm9, VALUE).collect();
    assert_eq!(known, [(Module::Overlay1, VALUE)]);
    assert_eq!(chart.starting_at(Module::Arm9, VALUE | 1).count(), 0);
    let end = memory.region(Module::Overlay1).ok_or("no module")?.end();
    assert!(chart.covers(Module::Overlay1, end + 15));
    assert!(!chart.covers(Module::Overlay1, end + 16));
    assert!(!chart.covers(Module::Overlay1, FIRST - 1));
    Ok(())
}
