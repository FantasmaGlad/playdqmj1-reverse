use dqmj1_map::image::Module;

use crate::check::{Sample, function, place, span};
use crate::evidence::{BENCH, note};
use crate::overlays::{check_overlay, overlay_note};
use crate::support::TestResult;

const BASE: u32 = 0x0210_0000;
const OWN: u32 = BASE;
const READER: u32 = BASE + 8;
const TABLE: u32 = BASE + 16;
const RESIDENT_READER: u32 = 0x0200_0000;
const RESIDENT_TABLE: u32 = 0x0200_0010;
const NO_WORD: &str = "note note_2100000: the table holds no such word";

fn table_in_overlay0(word: &str) -> impl Fn(&mut Sample) {
    let evidence = format!(
        "The table at overlay0 {TABLE:#010x}, which overlay0 {READER:#010x} of the game reads, holds its address at {word}."
    );
    move |map| {
        map.modules[3].functions[1].reads = vec![place(Module::Overlay0, TABLE)];
        let notes = [overlay_note(OWN, &evidence), overlay_note(READER, BENCH)];
        map.annotate(Module::Overlay0, &notes.each_ref().map(String::as_str));
    }
}

#[test]
fn a_word_ends_before_its_data_does() -> TestResult {
    let judged = |name: &str, word: &str, size: u32| {
        check_overlay(name, |map| {
            table_in_overlay0(word)(map);
            map.modules[3].data = vec![span(TABLE, size)];
            map.modules[3].unattributed = vec![span(TABLE + size, 16 - size)];
        })
    };
    let second = "overlay0 0x02100014";
    assert_eq!(judged("word-whole", second, 8)?, "accepted");
    assert_eq!(judged("word-first", "overlay0 0x02100010", 6)?, "accepted");
    for size in [5, 6, 7] {
        let found = judged(&format!("word-cut-{size}"), second, size)?;
        assert!(found.contains(NO_WORD), "{size}: {found}");
    }
    Ok(())
}

#[test]
fn a_word_lies_in_the_module_of_its_table() -> TestResult {
    let judged = |name, word| check_overlay(name, table_in_overlay0(word));
    let same = judged("word-same-overlay", "overlay0 0x02100014")?;
    assert_eq!(same, "accepted");
    let found = judged("word-other-overlay", "overlay1 0x02100014")?;
    assert!(found.contains(NO_WORD), "{found}");
    Ok(())
}

#[test]
fn the_bounds_lie_in_the_module_of_the_function() -> TestResult {
    let judged = |name, first: &str, last: &str| {
        check_overlay(name, |map| {
            let evidence = format!(
                "Lies between {first} {BASE:#010x} and {last} {TABLE:#010x}, both of the game. It reaches no register and no data of the kit."
            );
            for (index, module) in [(3, Module::Overlay0), (4, Module::Overlay1)] {
                let facts = &mut map.modules[index];
                facts.functions = [BASE, READER, TABLE].map(|at| function(at, 8)).into();
                facts.data = vec![span(BASE + 24, 8)];
                facts.unattributed.clear();
                let named = |at, evidence| {
                    let own = format!("{module}_note_{at:x}");
                    overlay_note(at, evidence).replace(&format!("note_{at:x}"), &own)
                };
                let middle = if module == Module::Overlay0 {
                    evidence.as_str()
                } else {
                    BENCH
                };
                let notes = [
                    named(BASE, BENCH),
                    named(READER, middle),
                    named(TABLE, BENCH),
                ];
                map.annotate(module, &notes.each_ref().map(String::as_str));
            }
        })
    };
    assert_eq!(judged("bounds-own", "overlay0", "overlay0")?, "accepted");
    for (name, first, last) in [
        ("bounds-other", "overlay1", "overlay1"),
        ("bounds-first-other", "overlay1", "overlay0"),
        ("bounds-last-other", "overlay0", "overlay1"),
    ] {
        let found = judged(name, first, last)?;
        let expected = "note overlay0_note_2100008: it does not lie between them, seven functions apart at most";
        assert!(found.contains(expected), "{name}: {found}");
    }
    Ok(())
}

fn alone_in_overlay0(map: &mut Sample) {
    for facts in &mut map.modules {
        if matches!(facts.module, Module::Overlay1 | Module::Overlay2) {
            facts.functions.remove(0);
            facts.data.insert(0, span(BASE, 8));
        }
    }
}

#[test]
fn a_resident_word_aims_at_the_function_of_a_single_overlay() -> TestResult {
    let expected = "note note_2100000: another module has a function at the same address";
    for (side, origin, free) in [("game", "game", BENCH), ("kit", "sdk", "It names nothing.")] {
        let judged = |name: &str, alone: bool| {
            check_overlay(&format!("resident-{side}-{name}"), |map| {
                let evidence = format!(
                    "The table at arm9 {RESIDENT_TABLE:#010x}, which arm9 {RESIDENT_READER:#010x} of the {side} reads, holds its address at arm9 {RESIDENT_TABLE:#010x}."
                );
                map.first().functions[0].reads = vec![place(Module::Arm9, RESIDENT_TABLE)];
                let reader = note(RESIDENT_READER, "function", origin, free);
                map.annotate(Module::Arm9, &[&reader]);
                let own = note(OWN, "function", origin, &evidence);
                map.annotate(Module::Overlay0, &[&own]);
                if alone {
                    alone_in_overlay0(map);
                }
            })
        };
        assert_eq!(judged("alone", true)?, "accepted");
        let found = judged("shared", false)?;
        assert!(found.contains(expected), "{found}");
    }
    Ok(())
}

#[test]
fn a_resident_entry_aims_at_the_function_of_a_single_overlay() -> TestResult {
    let judged = |name, alone: bool| {
        check_overlay(name, |map| {
            let entry = overlay_note(OWN, BENCH)
                .replace("note_2100000", "condition_1")
                .replace(
                    "A sample.",
                    "Condition 1. The table at arm9 0x02000010 holds it.",
                );
            map.annotate(Module::Overlay0, &[&entry]);
            if alone {
                alone_in_overlay0(map);
            }
        })
    };
    assert_eq!(judged("resident-entry-alone", true)?, "accepted");
    let found = judged("resident-entry-shared", false)?;
    let expected = "note condition_1: another module has a function at the same address";
    assert!(found.contains(expected), "{found}");
    Ok(())
}
