use std::fs;

use dqmj1_link::hybrid::{fast_pool, require_private_bodies};
use dqmj1_link::memory::{Memory, Region};
use dqmj1_map::image::Module;
use dqmj1_map::json::{Value, parse};

use crate::rom::{ITCM, NOTHING, RETURN, call, jump, literal};
use crate::sample::Sample;
use crate::support::{TestResult, refusal, refuses};
use crate::world::{FAR_CALL, KIT, NAMER, TAIL, VALUE, World, rom, value_of};

pub const HYBRID: [&str; 6] = ["hybrid", "game.nds", "tree", "out.nds", "--map", "map"];

pub fn address(value: Option<&Value>) -> TestResult<u32> {
    let text = value.and_then(Value::as_text).ok_or("no address")?;
    Ok(u32::from_str_radix(text.trim_start_matches("0x"), 16)?)
}

pub fn apply(world: &World, memory: &mut Memory) -> TestResult<Value> {
    let description = parse(&fs::read_to_string(world.scratch.join("out.json"))?)?;
    for write in description
        .get("writes")
        .and_then(Value::as_list)
        .ok_or("no writes")?
    {
        let module = write
            .get("module")
            .and_then(Value::as_text)
            .and_then(Module::named);
        let module = module.ok_or("no module")?;
        let start = address(write.get("address"))?;
        let digits = write
            .get("bytes")
            .and_then(Value::as_text)
            .ok_or("no bytes")?;
        let digits = digits.as_bytes().as_chunks::<2>().0.iter();
        let bytes = digits.map(|digits| Ok(u8::from_str_radix(str::from_utf8(digits)?, 16)?));
        let bytes = bytes.collect::<TestResult<Vec<u8>>>()?;
        if module == Module::Arm9Itcm {
            memory.extend(module, start + u32::try_from(bytes.len())?);
        }
        memory.write(module, start, &bytes)?;
    }
    Ok(description)
}

pub fn word(memory: &Memory, module: Module, address: u32) -> Option<u32> {
    memory.image(module)?.word(address)
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn a_replaced_function_becomes_a_jump_to_its_space() -> TestResult {
    let world = World::new("replaced")?;
    let report = world.run(&HYBRID)?;
    assert!(
        report.contains("functions=1\n") && report.contains("overflow=0\n"),
        "{report}"
    );
    let (_, built) = world.load_from("out.nds")?;
    let at = |address| word(&built, Module::Overlay1, address);
    assert_eq!(at(VALUE), Some(jump(VALUE, VALUE + 4)));
    assert_eq!(at(VALUE + 8), Some(call(VALUE + 8, TAIL)));
    assert_eq!(at(VALUE + 16), Some(0xE7FF_DEFF));
    assert_eq!(at(NAMER - 4), Some(0xE7FF_DEFF));
    assert_eq!(at(NAMER + 8), Some(VALUE));
    let (_, mut memory) = world.load()?;
    let description = apply(&world, &mut memory)?;
    assert_eq!(memory, built);
    assert_eq!(
        description.get("rom").and_then(Value::as_text),
        Some(world.digest.as_str())
    );
    let functions = description
        .get("functions")
        .and_then(Value::as_list)
        .ok_or("none")?;
    assert_eq!(address(functions[0].get("placed"))?, VALUE + 4);
    assert_eq!(address(functions[0].get("entry"))?, VALUE);
    assert_eq!(functions[0].get("written"), Some(&Value::Bool(true)));
    assert_eq!(functions[0].get("counter"), Some(&Value::Null));
    assert_eq!(
        world.scratch.files()?,
        ["game.nds", "map", "out.json", "out.nds", "tree"]
    );
    Ok(())
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn bytes_left_in_the_fast_memory_keep_the_rom_readable() -> TestResult {
    let world = World::new("readable")?;
    let flags = dqmj1_link::object::elf::ALLOCATED;
    let sample = value_of().piece(".rodata.names", 1, flags, vec![7; 45]);
    world.object("battle/value", &sample.build())?;
    let report = world.run(&HYBRID)?;
    let named = "overflow=45\nfast_constants=battle/value.o .rodata.names\n";
    assert!(report.contains(named), "{report}");
    let (_, built) = world.load_from("out.nds")?;
    let fast = built.region(Module::Arm9Itcm).ok_or("no module")?;
    assert_eq!(fast.bytes[4..], [vec![7; 45], vec![0; 3]].concat());
    Ok(())
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn two_builds_write_the_same_bytes() -> TestResult {
    let world = World::new("same")?;
    let words = [NOTHING; 14];
    let large = value_of().function("tail", &words, &[]);
    world.object("battle/value", &large.build())?;
    let support = Sample::default().function("memcpy", &[NOTHING, RETURN], &[]);
    world.object("lib/string", &support.build())?;
    let first = world.run(&HYBRID)?;
    assert!(
        first.contains("common=memcpy\n") && first.contains("overflow=64\n"),
        "{first}"
    );
    let read = |name: &str| fs::read(world.scratch.join(name));
    let (built, description) = (read("out.nds")?, read("out.json")?);
    assert_eq!(world.run(&HYBRID)?, first);
    assert_eq!((read("out.nds")?, read("out.json")?), (built, description));
    Ok(())
}

#[test]
fn a_word_that_another_function_uses_is_kept() -> TestResult {
    let mut shared = rom();
    shared.overlays[1][16] = literal(NAMER, VALUE + 0x20);
    let world = World::of("shared", &shared)?;
    let reason = refusal(world.run(&HYBRID))?;
    let expected = "overlay1 0x02100040 uses 0x02100030 inside overlay1 value_of";
    assert!(reason.contains(expected), "{reason}");
    assert_eq!(world.scratch.files()?, ["game.nds", "map", "tree"]);
    Ok(())
}

#[test]
fn a_pointer_into_a_replaced_function_is_refused_or_named() -> TestResult {
    let mut pointed = rom();
    pointed.overlays[1][18] = VALUE + 0x20;
    let world = World::of("pointed", &pointed)?;
    let reason = refusal(world.run(&HYBRID))?;
    let expected = "overlay1 0x02100040 uses 0x02100030 inside overlay1 value_of";
    assert!(reason.contains(expected), "{reason}");
    let mut explained = rom();
    explained.arm9[0x206] = VALUE + 0x20;
    explained.overlays[0].resize(16, 0);
    let world = World::of("explained", &explained)?;
    let (_, memory) = world.load()?;
    let written = world.objects()?;
    let doubtful = require_private_bodies(&memory, &world.chart(&memory)?, &written.written())?;
    let expected = "arm9 0x02000800 uses 0x02100030 inside overlay1 value_of";
    assert_eq!(doubtful, [expected]);
    let mut entered = rom();
    entered.arm9[0x203] = call(FAR_CALL, VALUE + 0x20);
    entered.overlays[0].resize(16, 0);
    let world = World::of("entered", &entered)?;
    let facts = world.scratch.join("map/arm9/facts.json");
    let call = "{\"module\": null, \"address\": \"0x02100030\"}";
    let silent = fs::read_to_string(&facts)?.replace(&format!("{call}, "), "");
    assert!(!silent.contains(call), "{silent}");
    fs::write(facts, silent)?;
    let (_, memory) = world.load()?;
    let doubtful = require_private_bodies(&memory, &world.chart(&memory)?, &written.written())?;
    assert_eq!(doubtful, [expected]);
    let mut held = rom();
    held.overlays[1][25] = VALUE + 0x20;
    let world = World::of("held", &held)?;
    let (_, memory) = world.load()?;
    let doubtful = require_private_bodies(&memory, &world.chart(&memory)?, &written.written())?;
    assert_eq!(
        doubtful,
        ["overlay1 0x02100064 holds 0x02100030 inside value_of"]
    );
    Ok(())
}

#[test]
fn a_first_word_read_as_data_is_kept() -> TestResult {
    let mut read = rom();
    read.overlays[1][16] = literal(NAMER, VALUE);
    let world = World::of("first-word", &read)?;
    let expected = "overlay1 0x02100040 uses 0x02100010 inside overlay1 value_of";
    refuses(world.run(&HYBRID), expected)
}

#[test]
fn a_body_that_the_header_enters_is_kept() -> TestResult {
    let world = World::new("callback")?;
    let symbol = format!("kit {KIT:#010x}\n");
    world.scratch.put("tree/rom/eur/arm9.sym", symbol)?;
    let kit = Sample::default().function("kit", &[RETURN], &[]);
    world.object("battle/value", &kit.build())?;
    refuses(world.run(&HYBRID), "the header names 0x02000824 inside kit")
}

#[test]
fn a_listing_replaces_nothing_but_a_listing() -> TestResult {
    let world = World::new("listing")?;
    let source = world.scratch.put("source.json", &world.bytes)?;
    let run = |rom: &str, out: &str| {
        let (rom, out) = (world.path(rom), world.path(out));
        world.run(&["hybrid", &rom, "tree", &out, "--map", "map"])
    };
    refuses(run("source.json", "source.nds"), "over itself")?;
    refuses(
        run("game.nds", "source.nds"),
        "source.json is not the listing of a ROM",
    )?;
    refuses(run("game.nds", "other.json"), "need two names")?;
    assert_eq!(fs::read(source)?, world.bytes);
    Ok(())
}

#[test]
fn a_function_shorter_than_its_jump_is_refused() -> TestResult {
    let world = World::new("short")?;
    let symbol = format!("fast {ITCM:#010x}\n");
    world.scratch.put("tree/rom/eur/arm9-itcm.sym", symbol)?;
    let mut thumb = Sample::default().function("fast", &[RETURN], &[]);
    thumb.names[0].value = 1;
    world.object("battle/value", &thumb.build())?;
    refuses(world.run(&HYBRID), "fast is too short for a jump")
}

#[test]
fn a_fast_memory_in_use_is_refused() -> TestResult {
    refuses(fast_pool(&Memory::default()), "the fast memory is not free")?;
    let mut memory = Memory::default();
    let region = Region {
        address: ITCM,
        bytes: vec![0; 4],
        zeroed: 4,
    };
    memory.insert(Module::Arm9Itcm, region)?;
    refuses(fast_pool(&memory), "the fast memory is not free")
}

#[test]
fn a_symbol_inside_a_replaced_function_is_refused() -> TestResult {
    let world = World::new("inside")?;
    world.symbols(&[(VALUE, "value_of"), (VALUE + 8, "table"), (TAIL, "tail")])?;
    refuses(world.run(&HYBRID), "0x02100018 is a symbol inside value_of")?;
    Ok(())
}

#[test]
fn a_function_without_room_is_refused() -> TestResult {
    let world = World::new("room")?;
    let large = Sample::default().function("value_of", &vec![NOTHING; 0x2000], &[]);
    world.object("battle/value", &large.build())?;
    let reason = refusal(world.run(&HYBRID))?;
    let expected = "battle/value.o .text.value_of: no room for its 32768 bytes";
    assert!(reason.contains(expected), "{reason}");
    Ok(())
}

#[test]
fn a_map_of_another_rom_is_refused() -> TestResult {
    let world = World::new("map")?;
    let mut other = rom();
    other.overlays[1][25] ^= 1;
    let other = World::of("map-other", &other)?;
    let words = ["hybrid", "game.nds", "tree", "out.nds", "--map"];
    let map = other.path("map");
    refuses(
        world.run(&[&words[..], &[map.as_str()]].concat()),
        "the map of overlay1 describes another ROM",
    )?;
    Ok(())
}
