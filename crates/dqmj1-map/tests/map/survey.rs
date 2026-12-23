use dqmj1_map::decode::Mode;
use dqmj1_map::image::{Image, Module};
use dqmj1_map::survey::{Evidence, Seed, Territory, survey};

use crate::assembly::{
    CLEAR_R0, CLEAR_R4, JUMP_R1, JUMP_R12, LINK_HERE, POP, PUSH, RETURN, TABLE_LOWER_OR_SAME,
    TABLE_POSITIVE, bytes, call, call_thumb, compare_r0, halves, jump, jump_if_equal, literal,
};

const BASE: u32 = 0x0200_0800;

fn found(words: &[u32]) -> Vec<(u32, u32, Evidence)> {
    found_in(&bytes(words))
}

fn found_in(bytes: &[u8]) -> Vec<(u32, u32, Evidence)> {
    let territory = explore(bytes);
    let functions = territory.functions.values();
    functions
        .map(|function| {
            let start = function.body.entry;
            (start - BASE, function.body.end() - start, function.evidence)
        })
        .collect()
}

fn explore(bytes: &[u8]) -> Territory<'_> {
    let image = Image {
        module: Module::Arm9,
        address: BASE,
        bytes,
        zeroed: 0,
    };
    let mut territories = survey(vec![image], &[entry(BASE)]);
    territories.remove(0)
}

fn entry(address: u32) -> Seed {
    Seed {
        module: Module::Arm9,
        address,
        mode: Mode::Arm,
        evidence: Evidence::Entry,
        origin: address,
    }
}

#[test]
fn a_called_function_ends_after_its_literals() {
    let words = [
        PUSH,
        call(BASE + 4, BASE + 12),
        POP,
        literal(0, BASE + 12, BASE + 20),
        RETURN,
        0x1234_5678,
    ];
    assert_eq!(
        found(&words),
        [(0, 12, Evidence::Entry), (12, 12, Evidence::Call)]
    );
}

#[test]
fn a_bounded_table_reaches_every_entry_and_nothing_more() {
    let at = |index: u32| BASE + index * 4;
    let words = [
        compare_r0(1),
        TABLE_LOWER_OR_SAME,
        jump(at(2), at(7)),
        jump(at(3), at(5)),
        jump(at(4), at(6)),
        RETURN,
        RETURN,
        RETURN,
        0xFFFF_FFFF,
    ];
    let territory = bytes(&words);
    let territory = explore(&territory);
    let body = &territory.functions[&BASE].body;
    assert!(body.defects.is_empty(), "{:?}", body.defects);
    assert_eq!((body.end() - BASE, body.steps.len()), (32, 8));
}

#[test]
fn a_table_after_a_subtraction_is_bounded_by_the_earlier_comparison() {
    let at = |index: u32| BASE + index * 4;
    let words = [
        0xE353_0042,
        0xCA00_0006,
        0xE253_0041,
        TABLE_POSITIVE,
        jump(at(4), at(9)),
        jump(at(5), at(7)),
        jump(at(6), at(8)),
        RETURN,
        RETURN,
        RETURN,
    ];
    let words = bytes(&words);
    let body = &explore(&words).functions[&BASE].body;
    assert!(body.defects.is_empty(), "{:?}", body.defects);
    assert_eq!(body.steps[&at(3)].jumps, [at(5), at(6)]);
}

#[test]
fn a_computed_jump_into_unrolled_code_continues_in_it() {
    let words = [0xE08F_F102, 0xE1A0_0000, CLEAR_R0, CLEAR_R0, RETURN];
    assert_eq!(found(&words), [(0, 20, Evidence::Entry)]);
}

#[test]
fn thumb_functions_and_their_tables() {
    let mut code = bytes(&[PUSH, call_thumb(BASE + 4, BASE + 12), POP]);
    code.extend(halves(&[
        0x2801, 0xD808, 0x1800, 0x4478, 0x88C0, 0x0400, 0x1400, 0x4487, 0x0002, 0x0004, 0x2000,
        0x4770,
    ]));
    let territory = explore(&code);
    let function = &territory.functions[&(BASE + 12)];
    assert_eq!(function.body.mode, Mode::Thumb);
    assert!(
        function.body.defects.is_empty(),
        "{:?}",
        function.body.defects
    );
    assert_eq!(function.body.end() - BASE, 36);
    let jumps = &function.body.steps[&(BASE + 26)].jumps;
    assert_eq!(jumps, &[BASE + 32, BASE + 34]);
}

#[test]
fn padding_before_a_thumb_function_is_not_code() {
    let mut code = bytes(&[
        PUSH,
        call_thumb(BASE + 4, BASE + 16),
        call_thumb(BASE + 8, BASE + 24),
        POP,
    ]);
    code.extend(halves(&[0x4770, 0x1C00, 0xB500, 0xBD00, 0x4770]));
    let starts: Vec<u32> = found_in(&code).iter().map(|function| function.0).collect();
    assert_eq!(starts, [0, 16, 20, 24]);
}

#[test]
fn a_thumb_table_after_a_subtraction_is_bounded() {
    let mut code = bytes(&[PUSH, call_thumb(BASE + 4, BASE + 12), POP]);
    code.extend(halves(&[
        0x2815, 0xD809, 0x1C01, 0x3914, 0x1849, 0x4479, 0x88C9, 0x0409, 0x1409, 0x448F, 0x0002,
        0x0004, 0x2000, 0x4770,
    ]));
    let territory = explore(&code);
    let body = &territory.functions[&(BASE + 12)].body;
    assert!(body.defects.is_empty(), "{:?}", body.defects);
    assert_eq!(body.end() - BASE, 40);
}

#[test]
fn a_call_that_never_returns_does_not_run_into_the_literals() {
    let words = [
        PUSH,
        literal(0, BASE + 4, BASE + 12),
        call(BASE + 8, BASE + 16),
        0xFFFF_FFFF,
        jump(BASE + 16, BASE + 16),
    ];
    assert_eq!(
        found(&words),
        [(0, 16, Evidence::Entry), (16, 4, Evidence::Call)]
    );
    let words = bytes(&words);
    assert!(explore(&words).functions[&BASE].body.defects.is_empty());
}

#[test]
fn a_call_written_as_a_link_and_a_jump_returns() {
    let words = [
        PUSH,
        literal(1, BASE + 4, BASE + 20),
        LINK_HERE,
        JUMP_R1,
        POP,
        BASE + 24,
        RETURN,
    ];
    assert_eq!(
        found(&words),
        [(0, 24, Evidence::Entry), (24, 4, Evidence::Call)]
    );
    let words = bytes(&words);
    assert!(explore(&words).functions[&BASE].body.runs(BASE + 16));
}

#[test]
fn a_jump_through_a_literal_is_a_call_of_another_function() {
    let words = [literal(12, BASE, BASE + 8), JUMP_R12, BASE + 12, RETURN];
    assert_eq!(
        found(&words),
        [(0, 12, Evidence::Entry), (12, 4, Evidence::Call)]
    );
}

#[test]
fn a_pointer_in_data_leads_to_code_but_not_to_data() {
    let code = [
        PUSH,
        POP,
        PUSH,
        call(BASE + 12, BASE),
        POP,
        PUSH,
        CLEAR_R4,
        POP,
    ];
    let mut words = code.to_vec();
    words.extend([BASE + 20, BASE + 8, BASE + 41, 0]);
    let expected = [
        (0, 8, Evidence::Entry),
        (8, 12, Evidence::Pointer),
        (20, 12, Evidence::Pointer),
    ];
    assert_eq!(found(&words), expected);
}

#[test]
fn a_pointer_to_code_that_uses_unset_registers_is_refused() {
    let add_to_r4 = 0xE084_4005;
    let words = [
        PUSH,
        call(BASE + 4, BASE + 20),
        POP,
        add_to_r4,
        RETURN,
        RETURN,
        BASE + 12,
    ];
    let starts: Vec<u32> = found(&words).iter().map(|function| function.0).collect();
    assert_eq!(starts, [0, 20]);
}

#[test]
fn a_function_without_reference_is_found_between_two_others() {
    let words = [PUSH, call(BASE + 4, BASE + 20), POP, PUSH, POP, RETURN];
    let expected = [
        (0, 12, Evidence::Entry),
        (12, 8, Evidence::Sequence),
        (20, 4, Evidence::Call),
    ];
    assert_eq!(found(&words), expected);
}

#[test]
fn a_pointer_to_an_entry_of_a_jump_table_does_not_cut_it() {
    let at = |index: u32| BASE + index * 4;
    let words = [
        PUSH,
        call(at(1), at(3)),
        POP,
        compare_r0(1),
        TABLE_LOWER_OR_SAME,
        jump(at(5), at(8)),
        jump(at(6), at(8)),
        jump(at(7), at(8)),
        RETURN,
        at(6),
    ];
    let expected = [(0, 12, Evidence::Entry), (12, 24, Evidence::Call)];
    assert_eq!(found(&words), expected);
}

#[test]
fn a_function_hidden_after_a_jump_over_its_prologue_is_found() {
    let words = [
        PUSH,
        call(BASE + 4, BASE + 12),
        POP,
        0xE92D_4010,
        CLEAR_R4,
        jump(BASE + 20, BASE + 32),
        0xE92D_4010,
        0xE3A0_4001,
        0xE1A0_0004,
        0xE8BD_8010,
    ];
    let expected = [
        (0, 12, Evidence::Entry),
        (12, 12, Evidence::Call),
        (24, 16, Evidence::Sequence),
    ];
    assert_eq!(found(&words), expected);
}

#[test]
fn a_prologue_that_leads_to_no_instruction_hides_no_function() {
    let words = [
        PUSH,
        call(BASE + 4, BASE + 12),
        POP,
        0xE92D_4010,
        CLEAR_R4,
        jump(BASE + 20, BASE + 32),
        0xE92D_4010,
        0xFFFF_FFFF,
        0xE1A0_0004,
        0xE8BD_8010,
    ];
    let expected = [(0, 12, Evidence::Entry), (12, 28, Evidence::Call)];
    assert_eq!(found(&words), expected);
}

#[test]
fn code_that_runs_into_a_called_function_is_one_of_its_own() {
    let swap = 0xE021_1003;
    let words = [PUSH, call(BASE + 4, BASE + 20), POP, swap, swap, PUSH, POP];
    let expected = [
        (0, 12, Evidence::Entry),
        (12, 8, Evidence::Sequence),
        (20, 8, Evidence::Call),
    ];
    assert_eq!(found(&words), expected);
}

#[test]
fn a_table_without_comparison_is_as_long_as_its_branches() {
    let at = |index: u32| BASE + index * 4;
    let words = [
        TABLE_LOWER_OR_SAME,
        jump(at(1), at(5)),
        jump(at(2), at(4)),
        jump(at(3), at(5)),
        CLEAR_R0,
        RETURN,
    ];
    let words = bytes(&words);
    let body = &explore(&words).functions[&BASE].body;
    assert_eq!(body.steps[&BASE].jumps, [at(2), at(3)]);
    assert!(body.defects.is_empty(), "{:?}", body.defects);
}

#[test]
fn an_epilogue_alone_is_no_function() {
    let words = [PUSH, call(BASE + 4, BASE + 16), POP, POP, RETURN];
    assert_eq!(
        found(&words),
        [(0, 12, Evidence::Entry), (16, 4, Evidence::Call)]
    );
}

#[test]
fn a_pointer_into_the_memory_of_two_overlays_proves_nothing() {
    let high = 0x0218_0000;
    let resident = bytes(&[literal(0, BASE, BASE + 8), RETURN, high + 12]);
    let (short, long) = (bytes(&[RETURN]), bytes(&[RETURN, 7, 7, PUSH, POP, RETURN]));
    let image = |module, address, bytes, zeroed| Image {
        module,
        address,
        bytes,
        zeroed,
    };
    for (zeroed, expected) in [(0, 1), (64, 0)] {
        let images = vec![
            image(Module::Arm9, BASE, &resident[..], 0),
            image(Module::Overlay0, high, &short[..], zeroed),
            image(Module::Overlay1, high, &long[..], 0),
        ];
        let overlay = |address| Seed {
            module: Module::Overlay1,
            ..entry(address)
        };
        let seeds = [entry(BASE), overlay(high), overlay(high + 20)];
        let territories = survey(images, &seeds);
        let pointed = territories[2].functions.values();
        let pointed = pointed.filter(|function| function.evidence == Evidence::Pointer);
        assert_eq!(pointed.count(), expected);
    }
}

#[test]
fn an_unreachable_epilogue_belongs_to_the_function_before() {
    let words = [
        PUSH,
        call(BASE + 4, BASE + 16),
        jump(BASE + 8, BASE + 4),
        POP,
        RETURN,
    ];
    assert_eq!(
        found(&words),
        [(0, 16, Evidence::Entry), (16, 4, Evidence::Call)]
    );
}

#[test]
fn a_jump_into_the_middle_of_a_function_does_not_split_it() {
    let words = [
        PUSH,
        call(BASE + 4, BASE + 20),
        call(BASE + 8, BASE + 12),
        PUSH,
        jump(BASE + 16, BASE + 24),
        PUSH,
        CLEAR_R0,
        POP,
    ];
    let expected = [
        (0, 12, Evidence::Entry),
        (12, 8, Evidence::Call),
        (20, 12, Evidence::Call),
    ];
    assert_eq!(found(&words), expected);
}

#[test]
fn a_conditional_jump_keeps_both_ways() {
    let words = [
        compare_r0(0),
        jump_if_equal(BASE + 4, BASE + 12),
        RETURN,
        CLEAR_R0,
        RETURN,
    ];
    assert_eq!(found(&words), [(0, 20, Evidence::Entry)]);
}
