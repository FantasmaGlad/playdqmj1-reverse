use std::collections::BTreeSet;
use std::fs;

use dqmj1_link::object::elf::ALLOCATED;
use dqmj1_link::relocate::{Aim, Kind, survey};
use dqmj1_map::image::Module;

use crate::hybrid::apply;
use crate::rom::{ENTRY, NOTHING, OVERLAY, POP, PUSH, RETURN, call, jump, jump_if_equal, literal};
use crate::sample::Sample;
use crate::support::{TestResult, refuses};
use crate::world::{DATA, FAR_CALL, FIRST, KIT, NAMER, TABLE, TAIL, VALUE, World, rom, value_of};

const WORDS: [&str; 5] = ["game.nds", "tree", "out.nds", "--map", "map"];
pub const PARTIAL: [&str; 3] = ["--module", "overlay1", "--partial"];

pub fn module(world: &World, options: &[&str]) -> TestResult<String> {
    world.run(&["data", "game.nds", "tree", "--map", "map"])?;
    Ok(world.run(&[&["module"], &WORDS[..], options].concat())?)
}

fn pins(world: &World, module: Module) -> TestResult<Vec<(u32, String)>> {
    let (_, memory) = world.load()?;
    let objects = world.objects()?;
    let chart = world.chart(&memory)?;
    let found = survey(
        &memory,
        &chart,
        &BTreeSet::from([module]),
        &objects.written(),
    );
    let pinned = found.pinned.into_iter();
    Ok(pinned
        .map(|((_, address), reason)| (address, reason))
        .collect())
}

#[test]
fn every_branch_and_pointer_is_found() -> TestResult {
    let world = World::new("sites")?;
    let (_, memory) = world.load()?;
    let chart = world.chart(&memory)?;
    let linked = BTreeSet::from([Module::Overlay1]);
    let found = survey(&memory, &chart, &linked, &world.objects()?.written());
    let mut sites: Vec<_> = found
        .sites
        .iter()
        .map(|site| (site.address, site.kind, site.aim))
        .collect();
    sites.sort_by_key(|site| site.0);
    let at = |address| Aim::At((Module::Overlay1, address));
    let expected = [
        (FAR_CALL, Kind::Branch, at(TAIL)),
        (TABLE, Kind::Pointer, at(NAMER)),
        (FIRST + 4, Kind::Branch, at(VALUE)),
        (FIRST + 8, Kind::Branch, at(TAIL)),
        (NAMER + 8, Kind::Pointer, at(VALUE)),
        (TAIL + 4, Kind::Branch, at(NAMER)),
        (DATA, Kind::Pointer, at(NAMER)),
        (DATA + 4, Kind::Pointer, at(FIRST)),
    ];
    assert_eq!(sites, expected);
    assert!(
        found.pinned.is_empty() && found.unreached.is_empty(),
        "{found:?}"
    );
    Ok(())
}

#[test]
fn a_function_that_can_not_be_followed_stays() -> TestResult {
    assert_eq!(pins(&World::new("free")?, Module::Overlay1)?, []);
    let mut unclear = rom();
    unclear.arm9[0x203] = call(FAR_CALL, OVERLAY);
    unclear.overlays[0] = vec![PUSH, POP, 0, OVERLAY];
    let found = pins(&World::of("unclear", &unclear)?, Module::Overlay1)?;
    assert_eq!(
        found,
        [(FIRST, "is called by an unclear or Thumb branch".to_owned())]
    );
    let mut named = rom();
    named.arm9[0x20A] = OVERLAY;
    named.overlays[0] = vec![PUSH, POP, 0, OVERLAY];
    let found = pins(&World::of("named", &named)?, Module::Overlay1)?;
    let reason = "is named by an unclear pointer".to_owned();
    assert_eq!(found, [(FIRST, reason)]);
    let mut thumb = rom();
    thumb.arm9[0x202] = call(ENTRY + 8, KIT) & 0x00FF_FFFF | 0xFA00_0000;
    let far = TAIL - ((KIT + 6) & !3);
    let (high, low) = (0xF000 | far >> 12 & 0x7FF, 0xE800 | far >> 1 & 0x7FF);
    thumb.arm9[0x208] = 0xB500 | high << 16;
    thumb.arm9[0x209] = low | 0xBD00 << 16;
    let found = pins(&World::of("thumb", &thumb)?, Module::Overlay1)?;
    let reason = "is called by an unclear or Thumb branch".to_owned();
    assert_eq!(found, [(TAIL, reason)]);
    Ok(())
}

#[test]
fn a_function_named_in_the_middle_stays() -> TestResult {
    let mut beside = rom();
    beside.overlays[1][16] = literal(NAMER, VALUE + 0x20);
    let found = pins(&World::of("beside", &beside)?, Module::Overlay1)?;
    let places: Vec<u32> = found.iter().map(|found| found.0).collect();
    assert_eq!(places, [VALUE, NAMER], "{found:?}");
    let mut middle = rom();
    middle.overlays[1][18] = FIRST + 8;
    let found = pins(&World::of("middle", &middle)?, Module::Overlay1)?;
    assert_eq!(found, [(FIRST, "is named in the middle".to_owned())]);
    let mut own = rom();
    own.overlays[1][18] = NAMER + 4;
    let found = pins(&World::of("own", &own)?, Module::Overlay1)?;
    assert_eq!(
        found,
        [(NAMER, "holds an address inside itself".to_owned())]
    );
    Ok(())
}

#[test]
fn a_function_tied_to_its_neighbour_stays() -> TestResult {
    let mut falling = rom();
    falling.overlays[1][3] = NOTHING;
    let found = pins(&World::of("falling", &falling)?, Module::Overlay1)?;
    let reasons: Vec<_> = found.iter().map(|(at, why)| (*at, why.as_str())).collect();
    let expected = [
        (FIRST, "0x02100010 follows its last instruction"),
        (VALUE, "is entered without a branch"),
    ];
    assert_eq!(reasons, expected);
    let mut near = rom();
    near.overlays[1][16] = 0xE28F_0000 | (DATA - NAMER - 8);
    let found = pins(&World::of("near", &near)?, Module::Overlay1)?;
    assert_eq!(found, [(NAMER, "reads what is beside it".to_owned())]);
    let found = pins(&World::new("header")?, Module::Arm9)?;
    let reason = "is named by the header of the ROM".to_owned();
    assert_eq!(found, [(ENTRY, reason.clone()), (KIT, reason)]);
    Ok(())
}

#[test]
fn a_branch_outside_every_function_holds_its_target() -> TestResult {
    for (module, at) in [(Module::Arm9, TABLE + 4), (Module::Overlay1, DATA + 8)] {
        let mut stray = rom();
        if module == Module::Arm9 {
            stray.arm9[0x20B] = call(at, TAIL);
        } else {
            stray.overlays[1][25] = call(at, TAIL);
        }
        let world = World::of(&format!("stray-{module}"), &stray)?;
        let (_, memory) = world.load()?;
        let chart = world.chart(&memory)?;
        let linked = BTreeSet::from([Module::Overlay1]);
        let found = survey(&memory, &chart, &linked, &world.objects()?.written());
        let target = (Module::Overlay1, TAIL);
        assert_eq!(found.unreached, [((module, at), vec![target])]);
        let reason = found.pinned.get(&target).map(String::as_str);
        assert_eq!(
            reason,
            Some("is the target of a word outside every function")
        );
    }
    Ok(())
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn what_is_not_followed_is_named() -> TestResult {
    let mut hidden = rom();
    hidden.overlays[1][6] = jump(VALUE + 8, VALUE + 16);
    hidden.overlays[1][7] = call(VALUE + 12, TAIL);
    hidden.overlays[1][25] = FIRST + 4;
    let world = World::of("hidden", &hidden)?;
    let long = Sample::default().function("tail", &[NOTHING, RETURN], &[]);
    let long = long.piece(".rodata.far", 1, ALLOCATED, vec![1; 96]);
    world.object("battle/value", &long.build())?;
    let report = module(&world, &PARTIAL)?;
    for expected in [
        "unreached=overlay1/0x0210001c\n",
        "doubtful=overlay1 0x02100064 holds 0x02100004 inside overlay1 0x02100000\n",
        "overflow=96\n",
        "fast_constants=battle/value.o .rodata.far\n",
    ] {
        assert!(report.contains(expected), "{expected}: {report}");
    }
    Ok(())
}

#[test]
fn a_symbol_inside_a_moved_function_is_refused() -> TestResult {
    let world = World::new("inner")?;
    world.symbols(&[(FIRST + 4, "inner"), (VALUE, "value_of"), (TAIL, "tail")])?;
    let refused = module(&world, &PARTIAL).map_err(|err| std::io::Error::other(err.to_string()));
    refuses(refused, "0x02100004 is a symbol inside overlay1 0x02100000")
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn a_module_moves_with_everything_that_aims_at_it() -> TestResult {
    let world = World::new("moved")?;
    let report = module(&world, &PARTIAL)?;
    assert!(
        report.starts_with("status=PARTIAL\naction=module\n"),
        "{report}"
    );
    assert!(
        report.contains("remaining=3\nunsettled=0\nmoved=3\nbranches=3\npointers=4\n"),
        "{report}"
    );
    let (_, built) = world.load_from("out.nds")?;
    let ours = built.image(Module::Overlay1).ok_or("no module")?;
    let (value, first, namer, tail) = (OVERLAY, OVERLAY + 12, OVERLAY + 28, OVERLAY + 40);
    assert_eq!(ours.word(value + 4), Some(call(value + 4, tail)));
    assert_eq!(ours.word(first), Some(PUSH));
    assert_eq!(ours.word(first + 4), Some(call(first + 4, value)));
    assert_eq!(ours.word(first + 8), Some(call(first + 8, tail)));
    assert_eq!(ours.word(namer), Some(literal(NAMER, NAMER + 8)));
    assert_eq!(ours.word(namer + 8), Some(value));
    assert_eq!(ours.word(tail + 4), Some(jump_if_equal(tail + 4, namer)));
    assert_eq!(ours.word(tail + 16), Some(0xE7FF_DEFF));
    assert_eq!(ours.word(DATA), Some(namer));
    assert_eq!(ours.word(DATA + 4), Some(first));
    assert_eq!(ours.word(DATA + 8), Some(7));
    let program = built.image(Module::Arm9).ok_or("no program")?;
    assert_eq!(program.word(TABLE), Some(namer));
    assert_eq!(program.word(FAR_CALL), Some(call(FAR_CALL, tail)));
    let (_, mut memory) = world.load()?;
    apply(&world, &mut memory)?;
    assert_eq!(memory, built);
    Ok(())
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn a_shift_leaves_the_bytes_that_it_is_given() -> TestResult {
    let world = World::new("shift")?;
    module(&world, &PARTIAL)?;
    let before = fs::read(world.scratch.join("out.nds"))?;
    let words = [&["shift"], &WORDS[..], &PARTIAL[..], &["--by", "36"]].concat();
    let report = world.run(&words)?;
    assert!(
        report.starts_with("status=PARTIAL\naction=shift\n"),
        "{report}"
    );
    assert!(
        report.contains("by=36\n") && report.contains("overflow=0\n"),
        "{report}"
    );
    let (_, built) = world.load_from("out.nds")?;
    let ours = built.image(Module::Overlay1).ok_or("no module")?;
    assert_eq!(ours.word(OVERLAY + 32), Some(0xE7FF_DEFF));
    assert_eq!(ours.word(OVERLAY + 36), Some(PUSH));
    assert_ne!(before, fs::read(world.scratch.join("out.nds"))?);
    let far = [&["shift"], &WORDS[..], &PARTIAL[..], &["--by", "92"]].concat();
    refuses(world.run(&far), "no run of functions longer than 92 bytes")?;
    Ok(())
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn a_module_is_whole_only_when_every_function_is_written() -> TestResult {
    let world = World::new("whole")?;
    world.symbols(&[
        (FIRST, "first"),
        (VALUE, "value_of"),
        (NAMER, "namer"),
        (TAIL, "tail"),
    ])?;
    let whole = value_of()
        .function("first", &[PUSH, 0xEBFF_FFFE, POP], &[(4, "value_of", 28)])
        .function("namer", &[NOTHING, 0], &[(4, "value_of", 2)])
        .function("tail", &[NOTHING], &[]);
    world.object("battle/value", &whole.build())?;
    let report = module(&world, &["--module", "overlay1"])?;
    assert!(
        report.starts_with("status=WHOLE\n") && report.contains("remaining=0\n"),
        "{report}"
    );
    let (_, built) = world.load_from("out.nds")?;
    let ours = built.image(Module::Overlay1).ok_or("no module")?;
    assert_eq!(ours.word(OVERLAY + 28), Some(OVERLAY));
    assert_eq!(ours.word(DATA), Some(OVERLAY + 24));
    Ok(())
}

#[test]
fn a_module_without_all_its_sources_is_refused() -> TestResult {
    let world = World::new("partial")?;
    refuses(
        module(&world, &["--module", "overlay1"])
            .map_err(|err| std::io::Error::other(err.to_string())),
        "without a source: 3 of the game, 0 of unsettled origin",
    )?;
    assert!(!world.scratch.join("out.nds").exists());
    Ok(())
}

#[test]
fn a_pinned_function_that_grew_is_refused() -> TestResult {
    let mut unclear = rom();
    unclear.arm9[0x203] = call(FAR_CALL, OVERLAY);
    unclear.overlays[0] = vec![PUSH, POP, 0, OVERLAY];
    let world = World::of("grew", &unclear)?;
    let large = Sample::default().function("first", &[NOTHING; 5], &[]);
    world.object("battle/value", &large.build())?;
    world.run(&["data", "game.nds", "tree", "--map", "map"])?;
    let words = [&["module"], &WORDS[..], &PARTIAL[..]].concat();
    refuses(
        world.run(&words),
        "unclear or Thumb branch, and it does not fit there",
    )?;
    Ok(())
}

#[test]
fn stale_data_is_refused() -> TestResult {
    let world = World::new("data")?;
    let report = world.run(&["data", "game.nds", "tree", "--map", "map"])?;
    assert!(report.contains("pointers=5\n"), "{report}");
    let path = world.scratch.join("tree/rom/eur/data.txt");
    let text = fs::read_to_string(&path)?;
    assert!(
        text.contains("overlay1 0x0210005c 8 names pointers : 0x0 0x4\n"),
        "{text}"
    );
    assert!(
        text.contains("overlay1 0x02100064 4 overlay1_02100064\n"),
        "{text}"
    );
    let words = [&["module"], &WORDS[..], &PARTIAL[..]].concat();
    fs::write(&path, text.replace("pointers : 0x0 0x4", "pointers : 0x0"))?;
    let line = 1 + text
        .lines()
        .take_while(|line| !line.contains("names"))
        .count();
    refuses(
        world.run(&words),
        format!("data.txt:{line}: differs from the ROM"),
    )?;
    fs::remove_file(&path)?;
    refuses(world.run(&words), "data.txt")?;
    Ok(())
}
