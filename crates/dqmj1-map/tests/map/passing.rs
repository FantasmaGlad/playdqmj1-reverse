use dqmj1_map::image::Module;

use crate::assembly::{CALL_R1, CLEAR_R0, POP, PUSH, RETURN, call, jump_if_equal, literal};
use crate::facts::{BASE, place, single};
use crate::support::TestResult;

const STORE_R0_AT_R1: u32 = 0xE581_0000;
const STORE_R1_AT_R2_INDEX_R0: u32 = 0xE782_1000;
const STORE_R1_AT_R0_INDEX_R2: u32 = 0xE780_1002;
const STORE_R2_AT_R0: u32 = 0xE580_2000;
const LOAD_R0_FROM_R1: u32 = 0xE591_0000;

fn reads_and_writes(words: &[u32]) -> TestResult<(Vec<u32>, Vec<u32>)> {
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
