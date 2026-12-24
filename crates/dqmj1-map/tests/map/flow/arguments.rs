use dqmj1_map::image::Module;

use super::{first, flows_of, functions_of, received, thumb};
use crate::assembly::{LOAD_R0_FROM_R1, POP, PUSH, RETURN, call};
use crate::facts::{BASE, HIGH};
use crate::support::TestResult;

const PASSED_THROUGH: &str = "E92D4008 EB000000 E8BD8008 E5910000 E12FFF1E";
const SLOT_BY_ADDRESS: &str = "E92D4008 E1A0000D EB000000 E8BD8008 E5900000 E12FFF1E";
const SLOT_REWRITTEN: &str = "E92D4008 E3A00001 E58D0000 E59D0000 E8BD8008";
const OPPOSITE_CONDITIONS: &str = "E3500000 03A01001 13A01002 E1A00001 E12FFF1E";
const CHANGED_CONDITION: &str = "E3500000 03A01001 E3500002 01A00001 E12FFF1E";
const OPPOSITE_BRANCH: &str = "E3500000 05900000 03A01000 0A000000 E3A01001 E5C01000 E12FFF1E";
const ACCUMULATOR: &str = "E3A01001 E3A02002 E0A30291 E12FFF1E";
const TAIL_JUMP: &str = "E51FC000 E12FFF1C 0200080C E7900002 E12FFF1E";
const UNKNOWN_TARGET: &str = "E92D4010 E5903000 E12FFF33 E8BD8010";
const STACK_ARGUMENT: &str = "E92D4010 E59D000C E8BD8010";
const STACK_FORWARDED: &str = "\
    E92D4010 E24DD008 E58D1000 EB000001 E28DD008 E8BD8010 E59D0000 E12FFF1E";
const STACK_OF_A_TAIL: &str = "E51FC000 E12FFF1C 0200080C E59D0004 E12FFF1E";
const HOMED: &str = "E92D000F E92D4010 E59D0010 E8BD4010 E28DD010 E12FFF1E";
const VARIADIC: &str = "\
    E92D000F E92D4008 E28D100C E59D0008 EB000002 E8BD4008 E28DD010 E12FFF1E E5910000 E12FFF1E";
const SYSTEM_CALL: &str = "E3A00001 EF030000 E12FFF1E";
const RECURSION: &str = "E92D4010 EB000000 E8BD8010 E92D4010 E5920000 EBFFFFF9 E8BD8010";
const RESULT_OF_AN_ARGUMENT: &str = "E92D4010 EB000002 E2804001 E5844000 E8BD8010 E12FFF1E";
const WORDS_TO_UNKNOWN: &str = "\
    E92D4010 E24DD008 E590C000 E88D0006 E3A01000 E3A02000 E3A03000 E12FFF3C E28DD008 E8BD8010";
const UNKNOWN_TAIL: &str = "E590C000 E59CC008 E12FFF1C";
const PUBLISHED: &str = "E92D0006 E59FC008 E58CD000 E28DD008 E12FFF1E 02000840";
const PUBLISHED_FIRST: &str = "\
    E92D4010 E24DD008 E59FC014 E58CD000 E88D0006 EB000001 E28DD008 E8BD8010 E12FFF1E 02000840";
const TWO_WORDS: &str = "E16D20F8 E59D0004 E28DD008 E12FFF1E";
const ALIGNED_ADDRESS: &str = "\
    E92D0006 E92D4010 E3CD0007 EB000002 E8BD4010 E28DD008 E12FFF1E E5900000 E12FFF1E";
const LOADED_TOGETHER: &str = "E89D0003 E12FFF1E";
const LOST_STACK: &str = "E92D4002 E3CDD007 EB000000 EAFFFFFE E59D0000 E12FFF1E";
const READ_R12: &str = "E59C0000 E12FFF1E";
const UNSET_VARIABLE: &str = "E92D4010 E3500000 13A04001 E1A00004 E8BD8010";
const SAVED_ONE_BY_ONE: &str = "E24DD008 E58D4004 E5D04000 E0840004 E59D4004 E28DD008 E12FFF1E";
const CALLS_R12: &str = "E92D4010 EB000000 E8BD8010 E59C0000 E12FFF1E";
const THUMB_STACK: &str = "B082 9802 B002 4770";
const THUMB_SAVED: &str = "B518 6808 BD18";

fn expect(cases: &[(&str, &str)]) -> TestResult {
    for (code, expected) in cases {
        assert_eq!(received(&first(code)?), *expected, "{code}");
    }
    Ok(())
}

#[test]
fn a_register_read_before_it_is_set_is_an_argument() -> TestResult {
    expect(&[
        (PASSED_THROUGH, "r1"),
        (TAIL_JUMP, "r0, r2"),
        (RECURSION, "r2"),
        (ACCUMULATOR, "r0, r3"),
        (RESULT_OF_AN_ARGUMENT, "r0"),
        (TWO_WORDS, "r3"),
    ])
}

#[test]
fn the_same_flags_decide_a_write_and_the_read_that_follows() -> TestResult {
    expect(&[
        (OPPOSITE_CONDITIONS, "r0"),
        (CHANGED_CONDITION, "r0, r1"),
        (OPPOSITE_BRANCH, "r0"),
    ])
}

#[test]
fn a_register_saved_to_align_the_stack_is_told_from_an_argument() -> TestResult {
    expect(&[
        (SLOT_REWRITTEN, ""),
        (SLOT_BY_ADDRESS, "r3? stack slot"),
        (HOMED, "r2"),
    ])
}

#[test]
fn a_word_above_the_stack_of_the_entry_is_an_argument() -> TestResult {
    expect(&[
        (STACK_ARGUMENT, "stack1"),
        (STACK_FORWARDED, "r1"),
        (STACK_OF_A_TAIL, "stack1"),
        (LOADED_TOGETHER, "stack0, stack1"),
        (LOST_STACK, "r1? stack slot"),
    ])
}

#[test]
fn what_cannot_be_decided_is_uncertain_and_never_silent() -> TestResult {
    expect(&[
        (
            UNKNOWN_TARGET,
            "r0, r1? unknown function, r2? unknown function",
        ),
        (
            WORDS_TO_UNKNOWN,
            "r0, r1? unknown function, r2? unknown function",
        ),
        (
            UNKNOWN_TAIL,
            "r0, r1? unknown function, r2? unknown function, r3? unknown function, \
             stack0? unknown function",
        ),
        (
            PUBLISHED,
            "r1? stack slot, r2? stack slot, stack0? stack slot",
        ),
        (PUBLISHED_FIRST, "r1? stack slot, r2? stack slot"),
        (
            ALIGNED_ADDRESS,
            "r1? stack slot, r2? stack slot, stack0? stack slot",
        ),
        (
            SYSTEM_CALL,
            "r1? system call, r2? system call, r3? system call",
        ),
        (
            VARIADIC,
            "r0, r1? stack slot, r2? stack slot, r3? stack slot, stack0? stack slot",
        ),
    ])
}

#[test]
fn a_register_that_no_prototype_gives_is_told_apart() -> TestResult {
    for (code, expected) in [
        (READ_R12, "r12"),
        (UNSET_VARIABLE, "r4"),
        (SAVED_ONE_BY_ONE, ""),
        (CALLS_R12, ""),
        (PASSED_THROUGH, ""),
    ] {
        let unusual = first(code)?.unusual;
        let unusual: Vec<String> = unusual.iter().map(ToString::to_string).collect();
        assert_eq!(unusual.join(", "), expected, "{code}");
    }
    Ok(())
}

#[test]
fn a_thumb_function_has_arguments_too() -> TestResult {
    for (code, expected) in [(THUMB_STACK, "stack0"), (THUMB_SAVED, "r1")] {
        assert_eq!(received(&thumb(code)?), expected, "{code}");
    }
    Ok(())
}

#[test]
fn an_argument_is_followed_through_any_number_of_calls() -> TestResult {
    let mut words = Vec::new();
    for index in 0..20 {
        let start = BASE + index * 12;
        words.extend([PUSH, call(start + 4, start + 12), POP]);
    }
    words.extend([LOAD_R0_FROM_R1, RETURN]);
    let found = functions_of(&words)?;
    assert_eq!(found.len(), 21);
    for flow in &found {
        assert_eq!(received(flow), "r1", "{:#x}", flow.address);
    }
    Ok(())
}

#[test]
fn a_call_that_several_overlays_may_answer_needs_them_all_to_read() {
    let caller = [PUSH, call(BASE + 4, HIGH), POP];
    let reads = [LOAD_R0_FROM_R1, RETURN];
    let ignores = [0xE3A0_0000, RETURN];
    let cases = [
        (&reads, &reads, "r1"),
        (&reads, &ignores, "r1? several overlays"),
        (&ignores, &ignores, ""),
    ];
    for (one, other, expected) in cases {
        let found = flows_of(
            &[
                (Module::Arm9, BASE, &caller),
                (Module::Overlay0, HIGH, one),
                (Module::Overlay1, HIGH, other),
            ],
            &[
                (Module::Arm9, BASE),
                (Module::Overlay0, HIGH),
                (Module::Overlay1, HIGH),
            ],
        );
        let caller = found.first().and_then(|functions| functions.first());
        assert_eq!(caller.map(received).as_deref(), Some(expected));
    }
}
