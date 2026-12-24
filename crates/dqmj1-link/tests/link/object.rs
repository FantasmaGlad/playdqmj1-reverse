use std::fs;

use dqmj1_link::object::elf::{ALLOCATED, GROUPED, NO_BITS, PROGRAM_BITS, WRITABLE};
use dqmj1_link::object::{ABSOLUTE_WORD, ARM_CALL};
use dqmj1_map::image::Module;

use crate::rom::{ENTRY, NOTHING, RETURN};
use crate::sample::{Named, Sample};
use crate::support::{TestResult, refusal, refuses};
use crate::world::{FIRST, VALUE, World, value_of};

fn refused(world: &World, sample: &Sample, expected: &str) -> TestResult {
    world.object("battle/value", &sample.build())?;
    let reason = refusal(world.objects())?;
    assert!(reason.contains("battle/value.o: "), "{reason}");
    assert!(reason.contains(expected), "{expected}: {reason}");
    Ok(())
}

#[test]
fn an_object_belongs_to_the_module_of_its_functions() -> TestResult {
    let world = World::new("module")?;
    let support = Sample::default().function("memcpy", &[RETURN], &[]);
    world.object("lib/string", &support.build())?;
    let objects = world.objects()?;
    let homes: Vec<_> = objects
        .all()
        .iter()
        .map(|object| (object.path.as_str(), object.module, object.is_common()))
        .collect();
    let expected = [
        ("battle/value", Module::Overlay1, false),
        ("lib/string", Module::Arm9Itcm, true),
    ];
    assert_eq!(homes, expected);
    let written: Vec<_> = objects.written().into_iter().collect();
    assert_eq!(written, [((Module::Overlay1, VALUE), "value_of")]);
    Ok(())
}

#[test]
fn an_unexpected_section_is_refused() -> TestResult {
    let world = World::new("sections")?;
    let whole = vec![0; 4];
    for (name, kind, flags) in [
        (".data.state", PROGRAM_BITS, ALLOCATED | WRITABLE),
        (".bss.state", NO_BITS, ALLOCATED | WRITABLE),
        (".rodata.zero", NO_BITS, ALLOCATED),
        (".rodata.kept", PROGRAM_BITS, ALLOCATED | WRITABLE),
        (".rodata.group", PROGRAM_BITS, ALLOCATED | GROUPED),
        (".rodata.a b", PROGRAM_BITS, ALLOCATED),
        (".init_array", PROGRAM_BITS, ALLOCATED),
        (".textual", PROGRAM_BITS, ALLOCATED),
        (".secret", PROGRAM_BITS, 0),
    ] {
        let sample = value_of().piece(name, kind, flags, whole.clone());
        refused(
            &world,
            &sample,
            &format!("section {name:?} is not expected"),
        )?;
    }
    let twice = value_of()
        .piece(".rodata.x", PROGRAM_BITS, ALLOCATED, whole.clone())
        .piece(".rodata.x", PROGRAM_BITS, ALLOCATED, whole);
    refused(&world, &twice, "appears twice")
}

#[test]
fn a_relocation_that_is_not_handled_is_refused() -> TestResult {
    let world = World::new("relocations")?;
    for kind in [0, 1, 3, 27, 38, 43, 44, 96, 255] {
        let sample =
            Sample::default().function("value_of", &[NOTHING, RETURN], &[(0, "tail", kind)]);
        let expected = format!(".text.value_of+0x0: relocation {kind} is not handled");
        refused(&world, &sample, &expected)?;
    }
    Ok(())
}

#[test]
fn an_unclear_symbol_is_refused() -> TestResult {
    let world = World::new("names")?;
    for (information, home, size, expected) in [
        (0x22, 1, 4, "is weak or has no C name"),
        (0x11, 1, 4, "is not a function in a section of code"),
        (0x12, 1, 0, "is not a function in a section of code"),
        (0x12, 1, 16, "is not a function in a section of code"),
        (0x12, 0xFFF1, 4, "is absolute"),
        (0x02, 0, 4, "is undefined"),
    ] {
        let mut sample = value_of();
        let text = "first".to_owned();
        sample.names.push(Named {
            text,
            home,
            value: 0,
            size,
            information,
        });
        refused(&world, &sample, expected)?;
    }
    let calls = [(0, "nowhere", ARM_CALL)];
    let sample = Sample::default().function("value_of", &[NOTHING], &calls);
    refused(&world, &sample, "nowhere is in no symbol file")?;
    refused(
        &world,
        &Sample::default().function("names", &[RETURN], &[]),
        "has no function at",
    )?;
    refused(&world, &Sample::default(), "it defines no function")?;
    let unknown = value_of().function("helper", &[RETURN], &[]);
    refused(&world, &unknown, "helper is in no symbol file")?;
    refused(
        &world,
        &Sample::default().function("helper", &[RETURN], &[]),
        "helper is in no symbol file",
    )
}

#[test]
fn a_function_has_one_definition_and_one_module() -> TestResult {
    let world = World::new("twice")?;
    world
        .scratch
        .put("tree/rom/eur/arm9.sym", format!("start {ENTRY:#010x}\n"))?;
    let both = value_of().function("start", &[RETURN], &[]);
    refused(
        &world,
        &both,
        "it belongs to several modules: start in arm9, value_of in overlay1",
    )?;
    world.object("battle/value", &value_of().build())?;
    world.object("battle/again", &value_of().build())?;
    refuses(
        world.objects(),
        "value_of is defined in battle/again.o and in battle/value.o",
    )?;
    world.symbols(&[
        (FIRST, "first"),
        (VALUE, "__aeabi_idiv"),
        (VALUE, "__aeabi_idivmod"),
        (VALUE + 0x3C, "tail"),
    ])?;
    for (path, name) in [("again", "__aeabi_idiv"), ("value", "__aeabi_idivmod")] {
        let same = Sample::default().function(name, &[RETURN], &[]);
        world.object(&format!("battle/{path}"), &same.build())?;
    }
    refuses(
        world.objects(),
        "__aeabi_idiv and __aeabi_idivmod both replace overlay1 0x02100010",
    )?;
    Ok(())
}

#[test]
fn a_symbol_of_an_absent_module_is_refused() -> TestResult {
    let world = World::new("absent")?;
    world
        .scratch
        .put("tree/rom/eur/overlay2.sym", "elsewhere 0x02100004\n")?;
    let calls = [(0, "elsewhere", ABSOLUTE_WORD)];
    let sample = Sample::default().function("value_of", &[NOTHING], &calls);
    refused(
        &world,
        &sample,
        "elsewhere is in overlay2, absent from memory",
    )?;
    let support = Sample::default().function("memset", &[NOTHING], &calls);
    refused(
        &world,
        &support,
        "elsewhere is in overlay2, absent from memory",
    )
}

#[test]
fn an_object_follows_its_source() -> TestResult {
    let world = World::new("sources")?;
    world.scratch.put("tree/menu/shop.c", "")?;
    world.scratch.put("tree/code/overlay1/0x02100000.c", "")?;
    world
        .scratch
        .put("tree/build/item/old.o", value_of().build())?;
    let reason = refusal(world.objects())?;
    assert!(reason.contains("menu/shop.c is not compiled"), "{reason}");
    assert!(
        reason.contains("build/item/old.o has no source"),
        "{reason}"
    );
    assert!(reason.starts_with("2 refusals"), "{reason}");
    fs::remove_file(world.scratch.join("tree/menu/shop.c"))?;
    fs::remove_file(world.scratch.join("tree/build/item/old.o"))?;
    world.objects()?;
    fs::remove_dir_all(world.scratch.join("tree/battle"))?;
    fs::remove_dir_all(world.scratch.join("tree/build/battle"))?;
    refuses(world.objects(), "holds no object")?;
    world.object("battle/value", b"")?;
    refuses(world.objects(), "battle/value.o: the header is cut")?;
    Ok(())
}

#[test]
fn only_the_sources_that_the_tree_compiles_are_counted() -> TestResult {
    let world = World::new("counted")?;
    for beside in [
        "scripts/check/tests/tree/battle/wheel.c",
        "site/tests/fixture/lib/string.c",
        "code/overlay1/0x02100000.c",
        ".cache/kept.c",
        ".kept.c",
        "docs/notes.txt",
    ] {
        world.scratch.put(&format!("tree/{beside}"), "")?;
    }
    assert_eq!(world.objects()?.all().len(), 1);
    world.scratch.put("tree/loose.c", "")?;
    world.scratch.put("tree/battle/.kept/deep.c", "")?;
    let reason = refusal(world.objects())?;
    assert!(reason.contains("loose.c is not compiled"), "{reason}");
    assert!(
        reason.contains("battle/.kept/deep.c is not compiled"),
        "{reason}"
    );
    assert!(reason.starts_with("2 refusals"), "{reason}");
    Ok(())
}

#[cfg(unix)]
#[test]
fn a_symbolic_link_is_refused() -> TestResult {
    let world = World::new("link")?;
    let (from, to) = (
        world.path("game.nds"),
        world.path("tree/build/battle/far.o"),
    );
    std::os::unix::fs::symlink(from, to)?;
    refuses(world.objects(), "far.o is a symbolic link")
}

#[test]
fn repeated_texts_are_kept_apart() -> TestResult {
    let world = World::new("texts")?;
    let merged = ALLOCATED | 0x30;
    let sample = value_of().piece(
        ".rodata.str1.4",
        PROGRAM_BITS,
        merged,
        b"ab\0\0ab\0\0".to_vec(),
    );
    world.object("battle/value", &sample.build())?;
    let objects = world.objects()?;
    let kept = dqmj1_link::object::elf::read(&objects.all()[0].bytes)?;
    assert_eq!(kept.sections[2].flags, ALLOCATED);
    Ok(())
}
