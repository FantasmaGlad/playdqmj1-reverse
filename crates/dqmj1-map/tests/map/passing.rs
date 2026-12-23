use dqmj1_map::image::Module;

use crate::assembly::{
    CALL_R1, CLEAR_R0, LOAD_R0_FROM_R1, POP, PUSH, RETURN, STORE_R0_AT_R1, STORE_R1_AT_R0, bytes,
    call, jump, jump_if_equal, literal,
};
use crate::facts::{BASE, HIGH, describe, place, single};
use crate::support::TestResult;

const STORE_R1_AT_R2_INDEX_R0: u32 = 0xE782_1000;
const STORE_R1_AT_R0_INDEX_R2: u32 = 0xE780_1002;
const STORE_R2_AT_R0: u32 = 0xE580_2000;

pub fn reads_and_writes(words: &[u32]) -> TestResult<(Vec<u32>, Vec<u32>)> {
    let facts = single(words, 0)?;
    let function = facts.functions.first().ok_or("no function")?;
    let offsets = |places: &[_]| {
        let own = places.iter().copied();
        let known = (BASE..BASE + 0x100).step_by(4);
        let found = own.filter_map(|found| {
            let mut known = known.clone();
            known.find(|address| found == place(Module::Arm9, *address))
        });
        found.map(|address| address - BASE).collect()
    };
    Ok((offsets(&function.reads), offsets(&function.writes)))
}

#[test]
fn a_store_with_an_index_writes_its_table() -> TestResult {
    for store in [STORE_R1_AT_R2_INDEX_R0, STORE_R1_AT_R0_INDEX_R2] {
        let words = [literal(2, BASE, BASE + 12), store, RETURN, BASE + 16, 7];
        assert_eq!(reads_and_writes(&words)?, (vec![], vec![16]), "{store:#x}");
    }
    Ok(())
}

#[test]
fn a_pointer_that_is_stored_is_read() -> TestResult {
    let words = [
        literal(2, BASE, BASE + 12),
        STORE_R2_AT_R0,
        RETURN,
        BASE + 16,
        7,
    ];
    assert_eq!(reads_and_writes(&words)?, (vec![16], vec![]));
    Ok(())
}

#[test]
fn what_a_register_still_holds_is_passed_only_to_a_function_that_uses_it() -> TestResult {
    let load = [LOAD_R0_FROM_R1, RETURN];
    let through = [
        PUSH,
        call(BASE + 28, BASE + 36),
        POP,
        LOAD_R0_FROM_R1,
        RETURN,
    ];
    let sometimes = [
        jump_if_equal(BASE + 24, BASE + 32),
        RETURN,
        LOAD_R0_FROM_R1,
        RETURN,
    ];
    let maybe = [0x13A0_1000, LOAD_R0_FROM_R1, RETURN];
    let cases: [(&[u32], Vec<u32>); 6] = [
        (&[RETURN], vec![]),
        (&[CLEAR_R0, 0xE3A0_1000, LOAD_R0_FROM_R1, RETURN], vec![]),
        (&load, vec![0x40]),
        (&through, vec![0x40]),
        (&sometimes, vec![0x40]),
        (&maybe, vec![0x40]),
    ];
    for (callee, reads) in cases {
        let mut words = vec![
            PUSH,
            literal(1, BASE + 4, BASE + 20),
            STORE_R0_AT_R1,
            call(BASE + 12, BASE + 24),
            POP,
            BASE + 0x40,
        ];
        words.extend(callee);
        words.resize(16, 1);
        words.extend([7, 8]);
        assert_eq!(
            reads_and_writes(&words)?,
            (reads, vec![0x40]),
            "{callee:x?}"
        );
    }
    Ok(())
}

#[test]
fn an_argument_is_followed_in_whatever_order_the_functions_lie() -> TestResult {
    let words = [
        PUSH,
        literal(1, BASE + 4, BASE + 20),
        STORE_R0_AT_R1,
        call(BASE + 12, BASE + 32),
        POP,
        BASE + 48,
        LOAD_R0_FROM_R1,
        RETURN,
        PUSH,
        call(BASE + 36, BASE + 24),
        POP,
        1,
        7,
    ];
    assert_eq!(reads_and_writes(&words)?, (vec![48], vec![48]));
    Ok(())
}

#[test]
fn a_register_pushed_to_align_the_stack_is_no_argument() -> TestResult {
    let words = [
        PUSH,
        literal(3, BASE + 4, BASE + 20),
        0xE583_0000,
        call(BASE + 12, BASE + 24),
        POP,
        BASE + 32,
        PUSH,
        POP,
        7,
    ];
    assert_eq!(reads_and_writes(&words)?, (vec![], vec![32]));
    Ok(())
}

#[test]
fn an_unknown_function_may_use_every_argument() -> TestResult {
    let words = [
        PUSH,
        literal(2, BASE + 4, BASE + 20),
        0xE582_0000,
        CALL_R1,
        POP,
        BASE + 24,
        7,
    ];
    assert_eq!(reads_and_writes(&words)?, (vec![24], vec![24]));
    Ok(())
}

#[test]
fn a_result_is_returned_only_to_a_caller_that_uses_it() -> TestResult {
    for (after, reads) in [(CLEAR_R0, vec![]), (0xE1A0_0000, vec![32])] {
        let words = [
            PUSH,
            call(BASE + 4, BASE + 16),
            after,
            POP,
            literal(0, BASE + 16, BASE + 28),
            0xE580_1000,
            RETURN,
            BASE + 32,
            7,
        ];
        let facts = single(&words, 0)?;
        let function = facts.functions.get(1).ok_or("no function")?;
        let expected: Vec<_> = reads
            .into_iter()
            .map(|offset| place(Module::Arm9, BASE + offset))
            .collect();
        assert_eq!(function.reads, expected);
        assert_eq!(function.writes, [place(Module::Arm9, BASE + 32)]);
    }
    Ok(())
}

#[test]
fn a_system_call_takes_arguments_and_changes_registers() -> TestResult {
    let words = [
        literal(1, BASE, BASE + 16),
        0xEF00_000B,
        STORE_R0_AT_R1,
        RETURN,
        BASE + 20,
        7,
    ];
    assert_eq!(reads_and_writes(&words)?, (vec![20], vec![]));
    Ok(())
}

const TABLE: u32 = 0x40;

fn passed_through(callee: &[u32]) -> TestResult<Vec<u32>> {
    let mut words = vec![
        PUSH,
        literal(1, BASE + 4, BASE + 28),
        STORE_R0_AT_R1,
        call(BASE + 12, BASE + 32),
        call(BASE + 16, BASE + 40),
        call(BASE + 20, BASE + 48),
        POP,
        BASE + TABLE,
    ];
    words.extend(callee);
    words.resize(18, 7);
    let (reads, writes) = reads_and_writes(&words)?;
    assert_eq!(writes, [TABLE]);
    Ok(reads)
}

#[test]
fn an_argument_goes_on_to_the_function_that_ends_its_callee() -> TestResult {
    let (first, second) = (BASE + 32, BASE + 40);
    let by_jump = [CLEAR_R0, jump(first + 4, second), LOAD_R0_FROM_R1, RETURN];
    let by_fall = [CLEAR_R0, CLEAR_R0, LOAD_R0_FROM_R1, RETURN];
    for callee in [by_jump, by_fall] {
        let callee = [&callee[..], &[RETURN]].concat();
        assert_eq!(passed_through(&callee)?, [TABLE], "{callee:x?}");
    }
    let unused = [CLEAR_R0, CLEAR_R0, CLEAR_R0, RETURN, RETURN];
    assert_eq!(passed_through(&unused)?, []);
    Ok(())
}

#[test]
fn a_register_that_a_call_leaves_undefined_is_no_argument() -> TestResult {
    let after_a_call = [
        PUSH,
        call(BASE + 28, BASE + 44),
        LOAD_R0_FROM_R1,
        POP,
        7,
        RETURN,
    ];
    let mut words = vec![
        PUSH,
        literal(1, BASE + 4, BASE + 20),
        STORE_R0_AT_R1,
        call(BASE + 12, BASE + 24),
        POP,
        BASE + TABLE,
    ];
    words.extend(after_a_call);
    words.resize(18, 7);
    assert_eq!(reads_and_writes(&words)?, (vec![], vec![TABLE]));
    Ok(())
}

#[test]
fn a_call_that_two_overlays_may_answer_uses_every_argument() -> TestResult {
    let target = HIGH + 8;
    let resident = [
        PUSH,
        literal(1, BASE + 4, BASE + 20),
        STORE_R0_AT_R1,
        call(BASE + 12, target),
        POP,
        BASE + 24,
        7,
    ];
    let long = [PUSH, POP, RETURN];
    for (other, zeroed, reads) in [(&long[..], 0, 1), (&long[..2], 16, 1), (&long[..2], 0, 0)] {
        let images = [
            (Module::Arm9, BASE, bytes(&resident), 0),
            (Module::Overlay0, HIGH, bytes(other), zeroed),
            (Module::Overlay1, HIGH, bytes(&long), 0),
        ];
        let mut entries = vec![
            (Module::Arm9, BASE),
            (Module::Overlay0, HIGH),
            (Module::Overlay1, HIGH),
            (Module::Overlay1, target),
        ];
        if other.len() == long.len() {
            entries.push((Module::Overlay0, target));
        }
        let facts = describe(&images, &entries);
        let function = facts.first().and_then(|facts| facts.functions.first());
        let function = function.ok_or("no function")?;
        assert_eq!(function.reads.len(), reads, "{other:x?} {zeroed}");
        assert_eq!(function.writes, [place(Module::Arm9, BASE + 24)]);
    }
    Ok(())
}

#[test]
fn a_function_without_known_caller_returns_its_result() -> TestResult {
    let words = [
        literal(0, BASE, BASE + 12),
        STORE_R1_AT_R0,
        RETURN,
        BASE + 16,
        7,
    ];
    assert_eq!(reads_and_writes(&words)?, (vec![16], vec![16]));
    Ok(())
}

fn returned_by_the_last(words: &[u32]) -> TestResult<bool> {
    let facts = single(words, 0)?;
    let function = facts.functions.last().ok_or("no function")?;
    let table = place(Module::Arm9, BASE + TABLE);
    assert_eq!(function.writes, [table]);
    Ok(function.reads == [table])
}

#[test]
fn a_pointer_to_a_function_makes_its_result_used() -> TestResult {
    for (word, used) in [(7, false), (BASE + 16, true)] {
        let mut words = vec![
            PUSH,
            call(BASE + 4, BASE + 16),
            CLEAR_R0,
            POP,
            literal(0, BASE + 16, BASE + 28),
            STORE_R1_AT_R0,
            RETURN,
            BASE + TABLE,
        ];
        words.resize(18, 7);
        words[17] = word;
        assert_eq!(returned_by_the_last(&words)?, used, "{word:#x}");
    }
    Ok(())
}

#[test]
fn the_result_of_a_last_call_is_the_result_of_its_caller() -> TestResult {
    for (after, used) in [(CLEAR_R0, false), (0xE1A0_0000, true)] {
        let last = BASE + 36;
        let mut words = vec![
            PUSH,
            call(BASE + 4, BASE + 28),
            after,
            call(BASE + 12, last),
            CLEAR_R0,
            POP,
            7,
            CLEAR_R0,
            jump(BASE + 32, last),
            literal(0, last, last + 12),
            STORE_R1_AT_R0,
            RETURN,
            BASE + TABLE,
        ];
        words.resize(18, 7);
        assert_eq!(returned_by_the_last(&words)?, used, "{after:#x}");
    }
    Ok(())
}
