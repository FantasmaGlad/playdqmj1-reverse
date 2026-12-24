use dqmj1_map::flow::{Answer, Kind, Left};
use dqmj1_map::image::Module;

use super::{first, flows_of, functions, functions_of, received, thumb};
use crate::assembly::{POP, PUSH, RETURN, call};
use crate::facts::{BASE, HIGH};
use crate::support::TestResult;

const BYTE: &str = "E5D00000 E12FFF1E";
const SIGNED_HALF: &str = "E1D000F0 E12FFF1E";
const CHOICE: &str = "E3500000 13A00001 03A00000 E12FFF1E";
const MINUS_ONE: &str = "E3E00000 E12FFF1E";
const CUT: &str = "E1A00800 E1A00820 E12FFF1E";
const CUT_SIGNED: &str = "E1A00C00 E1A00C40 E12FFF1E";
const COPY: &str = "E1A00001 E12FFF1E";
const NOTHING: &str = "E12FFF1E";
const SUM: &str = "E0800001 E12FFF1E";
const ENDLESS: &str = "EAFFFFFE";
const TOP_BIT: &str = "E1A00FA0 E12FFF1E";
const MASK: &str = "E200003F E12FFF1E";
const TWO: &str = "E3500000 05D10000 11D100D0 E12FFF1E";
const FROM_CALLEE: &str = "E92D4010 EB000000 E8BD8010 E1D000B0 E12FFF1E";
const ARGUMENT_BACK: &str = "E92D4010 E5D00000 EB000000 E8BD8010 E5810000 E12FFF1E";
const SPILLED: &str = "E92D4010 E24DD008 E5D00000 E58D0004 E59D0004 E28DD008 E8BD8010";
const SPILL_EXPOSED: &str = "\
    E92D4010 E24DD008 E5D00000 E58D0004 E28D0004 EB000002 E59D0004 E28DD008 E8BD8010 E5800000 \
    E12FFF1E";
const READ_RESULT: &str = "E92D4010 EB000001 E2804001 E8BD8010 E3A00001 E12FFF1E";
const IGNORED_RESULT: &str = "E92D4010 EB000001 E3A00000 E8BD8010 E3A00001 E12FFF1E";
const LONG_RESULT: &str = "E92D4010 EB000001 E0800001 E8BD8010 E0810392 E12FFF1E";
const POINTED: &str = "E92D4010 E5903000 E12FFF33 E3500000 E8BD8010 02000818 E3A00001 E12FFF1E";
const BY_TAIL: &str = "E51FC000 E12FFF1C 0200080C E5D00000 E12FFF1E";
const LEFT_TO_THE_SYSTEM: &str = "E92D4010 EB000001 EF030000 E8BD8010 E3A00001 E12FFF1E";
const ZERO: &str = "E1A00020 E12FFF1E";
const HALF: &str = "E1D000B0 E3A01001 E1600180 E12FFF1E";
const EXCHANGED: &str = "E1020091 E12FFF1E";
const ACCUMULATED: &str = "E3A01000 E0203191 E12FFF1E";
const EITHER_WIDTH: &str = "E5D01000 E1D020B0 E1810002 E12FFF1E";
const CLEARED: &str = "E3A0000F E3C0000E E12FFF1E";
const BELOW_STACK: &str = "E3A01001 E52D1004 E28DD004 E51D0004 E12FFF1E";
const FLAGS_AFTER_CALL: &str = "\
    E92D4010 E3500000 03A04001 15904000 EB000002 13A04000 E1A00004 E8BD8010 E12FFF1E";
const FALLS: &str = "E92D4010 EB000001 EB000001 E8BD8010 E3A01000 E5D00000 E12FFF1E";
const STORED_DOWNWARDS: &str = "\
    E92D4010 E24DD040 E5D00000 E58D0000 E28D2040 E5221004 E152000D 1AFFFFFC E59D0000 E28DD040 \
    E8BD8010";
const STORED_BELOW_BY_INDEX: &str = "\
    E92D4010 E24DD040 E5D04000 E58D4000 E5D03001 E28D203C E7021103 E59D0000 E28DD040 E8BD8010";
const STORED_UPWARDS: &str = "\
    E92D4010 E24DD040 E5D04000 E58D4000 E5D03001 E28D2004 E7821103 E59D0000 E28DD040 E8BD8010";
const THUMB_SIGNED_BYTE: &str = "5640 4770";
const THUMB_SIGNED_HALF: &str = "5E40 4770";
const THUMB_BYTE: &str = "7840 4770";
const THUMB_SHIFT: &str = "0FC0 4770";
const THUMB_CUT: &str = "0400 1400 4770";

const LOAD_R0_FROM_R0: u32 = 0xE590_0000;

fn names(left: &Left) -> String {
    let kinds = left.kinds.iter().map(|kind| Kind::name(*kind).to_owned());
    let words = left.words.iter().map(ToString::to_string);
    kinds.chain(words).collect::<Vec<_>>().join(", ")
}

fn expect(cases: &[(&str, &str)]) -> TestResult {
    for (code, expected) in cases {
        assert_eq!(names(&first(code)?.result), *expected, "{code}");
    }
    Ok(())
}

#[test]
fn a_result_has_the_narrowest_type_that_holds_it() -> TestResult {
    expect(&[
        (BYTE, "u8"),
        (SIGNED_HALF, "s16"),
        (CHOICE, "bool"),
        (MINUS_ONE, "s8"),
        (CUT, "u16"),
        (CUT_SIGNED, "s8"),
        (TOP_BIT, "bool"),
        (MASK, "u8"),
        (SUM, "word"),
        (TWO, "u8, s8"),
        (ZERO, "bool"),
        (HALF, "s16"),
        (EXCHANGED, "word"),
        (EITHER_WIDTH, "u16"),
        (CLEARED, "bool"),
        (BELOW_STACK, "word"),
        (FLAGS_AFTER_CALL, "bool, word"),
    ])
}

#[test]
fn a_register_returned_as_it_came_is_named() -> TestResult {
    expect(&[
        (COPY, "r1"),
        (NOTHING, "r0"),
        (ACCUMULATED, "r3"),
        (ENDLESS, ""),
    ])
}

#[test]
fn a_result_comes_from_the_last_function_called() -> TestResult {
    expect(&[(FROM_CALLEE, "u16"), (ARGUMENT_BACK, "u8"), (BY_TAIL, "u8")])
}

#[test]
fn a_value_kept_on_the_stack_keeps_its_type_until_its_address_leaves() -> TestResult {
    expect(&[
        (SPILLED, "u8"),
        (SPILL_EXPOSED, "word"),
        (STORED_DOWNWARDS, "word"),
        (STORED_BELOW_BY_INDEX, "word"),
        (STORED_UPWARDS, "u8"),
    ])
}

#[test]
fn a_function_that_runs_into_the_next_one_leaves_its_result() -> TestResult {
    let functions = functions(FALLS)?;
    let through = functions.get(1).ok_or("no function")?;
    assert_eq!(
        (names(&through.result), received(through)),
        ("u8".into(), "r0".into())
    );
    Ok(())
}

#[test]
fn a_thumb_function_has_a_result_too() -> TestResult {
    for (code, expected) in [
        (THUMB_SIGNED_BYTE, "s8"),
        (THUMB_SIGNED_HALF, "s16"),
        (THUMB_BYTE, "u8"),
        (THUMB_SHIFT, "bool"),
        (THUMB_CUT, "s16"),
    ] {
        assert_eq!(names(&thumb(code)?.result), expected, "{code}");
    }
    Ok(())
}

#[test]
fn a_result_that_several_overlays_may_give_is_read_by_no_one_for_sure() {
    let caller = [PUSH, call(BASE + 4, HIGH), LOAD_R0_FROM_R0, POP];
    let answer = [0xE3A0_0000, RETURN];
    let images = [
        (Module::Arm9, BASE, &caller[..]),
        (Module::Overlay0, HIGH, &answer),
        (Module::Overlay1, HIGH, &answer),
    ];
    let entries = images.map(|(module, address, _)| (module, address));
    let found = flows_of(&images, &entries);
    let answers = found.iter().skip(1).flatten().map(|flow| flow.result_read);
    assert_eq!(answers.collect::<Vec<_>>(), [Answer::Uncertain; 2]);
}

#[test]
fn a_long_chain_of_calls_is_followed_without_recursion() -> TestResult {
    let count = 20_000_u32;
    let end = BASE + (count + 2) * 4;
    let mut words = vec![PUSH];
    words.extend((1..=count).map(|index| call(BASE + index * 4, end)));
    words.extend([POP, RETURN]);
    let found = functions_of(&words)?;
    let first = found.first().ok_or("no function")?;
    assert_eq!(
        (names(&first.result), received(first)),
        ("r0".into(), String::new())
    );
    Ok(())
}

fn answers(code: &str) -> TestResult<(Answer, Answer)> {
    let functions = functions(code)?;
    let last = functions.last().ok_or("no function")?;
    Ok((last.result_read, last.result_high_read))
}

#[test]
fn a_caller_that_reads_the_result_is_found() -> TestResult {
    let (no, yes) = (Answer::No, Answer::Yes);
    assert_eq!(answers(READ_RESULT)?, (yes, no));
    assert_eq!(answers(IGNORED_RESULT)?, (no, no));
    assert_eq!(answers(LONG_RESULT)?, (yes, yes));
    assert_eq!(answers(POINTED)?, (Answer::Uncertain, no));
    assert_eq!(answers(LEFT_TO_THE_SYSTEM)?, (Answer::Uncertain, no));
    Ok(())
}
