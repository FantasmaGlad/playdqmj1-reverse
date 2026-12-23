use dqmj1_map::decode::Mode;
use dqmj1_map::image::Module;

use crate::assembly::{
    CLEAR_R0, LOAD_R0_FROM_R1, PUSH, RETURN, STORE_R1_AT_R0, STORE_R1_AT_R2, bytes, call,
    call_if_not_equal, halves, jump_if_not_equal, literal, literal_if_equal,
};
use crate::facts::{BASE, describe_mode, place};
use crate::passing::reads_and_writes;
use crate::support::TestResult;

const POOL: u32 = 0x40;
const CALLED: u32 = 0x50;
const FIRST: u32 = 0x80;
const SECOND: u32 = 0xC0;
const LOAD_R1_FROM_R0: u32 = 0xE590_1000;
const COPY_R0_FROM_R2: u32 = 0xE1A0_0002;
const ADD_R0_R2_R1: u32 = 0xE082_0001;

const MOVES_IN_THE_TABLE: [u32; 14] = [
    ADD_R0_R2_R1,
    0xE081_0002,
    0xE082_0181,
    0xE042_0001,
    0xE042_0181,
    0xE061_0002,
    0xE020_2391,
    0xE100_2381,
    0xE120_2381,
    0xE182_0001,
    0xE181_0002,
    0xE382_0001,
    0xE3C2_0003,
    0xE1C2_0001,
];

const LEAVES_THE_TABLE: [u32; 11] = [
    0xE081_0182,
    0xE041_0002,
    0xE062_0001,
    0xE020_1392,
    0xE000_0192,
    0xE160_0182,
    0xE181_0182,
    0xE202_0003,
    0xE1A0_0102,
    0xE022_0001,
    0xE3A0_0000,
];

fn found(code: &[u32]) -> TestResult<(Vec<u32>, Vec<u32>)> {
    let first = literal(2, BASE, BASE + POOL);
    let mut words = [&[first], code, &[RETURN]].concat();
    words.resize(64, 7);
    words[16] = BASE + FIRST;
    words[17] = BASE + SECOND;
    words[20] = LOAD_R0_FROM_R1;
    words[21] = RETURN;
    reads_and_writes(&words)
}

fn second(at: u32) -> u32 {
    literal_if_equal(2, BASE + at, BASE + POOL + 4)
}

#[test]
fn a_store_at_a_computed_address_writes_the_table() -> TestResult {
    for step in MOVES_IN_THE_TABLE {
        let stored = found(&[step, STORE_R1_AT_R0, CLEAR_R0])?;
        assert_eq!(stored, (vec![], vec![FIRST]), "{step:#010x}");
        let loaded = found(&[step, LOAD_R1_FROM_R0, CLEAR_R0])?;
        assert_eq!(loaded, (vec![FIRST], vec![]), "{step:#010x}");
    }
    Ok(())
}

#[test]
fn a_value_that_is_no_address_of_the_table_names_nothing() -> TestResult {
    for step in LEAVES_THE_TABLE {
        let lost = found(&[step, STORE_R1_AT_R0])?;
        assert_eq!(lost, (vec![FIRST], vec![]), "{step:#010x}");
        let known = found(&[STORE_R1_AT_R2, step, LOAD_R1_FROM_R0, CLEAR_R0])?;
        assert_eq!(known, (vec![], vec![FIRST]), "{step:#010x}");
    }
    Ok(())
}

#[test]
fn a_distance_between_two_addresses_is_no_address() -> TestResult {
    let words = [
        literal(3, BASE + 4, BASE + POOL + 4),
        0xE042_0003,
        STORE_R1_AT_R0,
        0xE583_1000,
    ];
    assert_eq!(found(&words)?, (vec![FIRST], vec![SECOND]));
    Ok(())
}

#[test]
fn an_offset_that_is_known_gives_the_exact_address() -> TestResult {
    let add_constant = [0xE3A0_1010, ADD_R0_R2_R1, STORE_R1_AT_R0, CLEAR_R0];
    let subtract_constant = [0xE3A0_1010, 0xE042_0001, STORE_R1_AT_R0, CLEAR_R0];
    assert_eq!(found(&add_constant)?, (vec![], vec![FIRST + 16]));
    assert_eq!(found(&subtract_constant)?, (vec![], vec![FIRST - 16]));
    Ok(())
}

#[test]
fn a_base_that_is_written_back_stays_in_the_table() -> TestResult {
    let cases = [
        (0xE482_1004, vec![FIRST, FIRST + 4]),
        (0xE5A2_1004, vec![FIRST + 4]),
        (0xE522_1004, vec![FIRST - 4]),
        (0xE8A2_000A, vec![FIRST, FIRST + 8]),
        (0xE922_000A, vec![FIRST - 8]),
        (0xE882_000A, vec![FIRST]),
    ];
    for (store, writes) in cases {
        let found = found(&[store, STORE_R1_AT_R2])?;
        assert_eq!(found, (vec![], writes), "{store:#010x}");
    }
    for (load, read, write) in [
        (0xE492_1004, FIRST, FIRST + 4),
        (0xE8B2_000A, FIRST, FIRST + 8),
        (0xE932_000A, FIRST - 8, FIRST - 8),
    ] {
        let found = found(&[load, STORE_R1_AT_R2])?;
        assert_eq!(found, (vec![read], vec![write]), "{load:#010x}");
    }
    Ok(())
}

#[test]
fn a_base_moved_by_a_register_forgets_its_offset() -> TestResult {
    let add_eight_to_r2 = 0xE282_2008;
    let stored = found(&[add_eight_to_r2, 0xE682_1003, STORE_R1_AT_R2])?;
    assert_eq!(stored, (vec![], vec![FIRST, FIRST + 8]));
    let loaded = found(&[add_eight_to_r2, 0xE692_1003, STORE_R1_AT_R2])?;
    assert_eq!(loaded, (vec![FIRST + 8], vec![FIRST]));
    Ok(())
}

#[test]
fn the_sum_of_two_tables_may_lie_in_both() -> TestResult {
    let words = [
        literal(3, BASE + 4, BASE + POOL + 4),
        0xE082_0003,
        STORE_R1_AT_R0,
        CLEAR_R0,
    ];
    assert_eq!(found(&words)?, (vec![], vec![FIRST, SECOND]));
    Ok(())
}

#[test]
fn an_offset_that_differs_on_two_paths_is_unknown() -> TestResult {
    let (sixteen, thirty_two_if_not_equal) = (0xE3A0_1010, 0x13A0_1020);
    let words = [
        sixteen,
        thirty_two_if_not_equal,
        ADD_R0_R2_R1,
        STORE_R1_AT_R0,
        CLEAR_R0,
    ];
    assert_eq!(found(&words)?, (vec![], vec![FIRST]));
    Ok(())
}

#[test]
fn an_address_given_to_a_coprocessor_is_neither_read_nor_written() -> TestResult {
    let clean_cache_at_r2 = 0xEE07_2F3A;
    assert_eq!(found(&[clean_cache_at_r2])?, (vec![], vec![]));
    Ok(())
}

#[test]
fn a_loop_that_moves_its_base_writes_the_table() -> TestResult {
    let words = [
        0xE482_1004,
        0xE351_0000,
        jump_if_not_equal(BASE + 12, BASE + 4),
    ];
    assert_eq!(found(&words)?, (vec![], vec![FIRST]));
    Ok(())
}

#[test]
fn a_base_with_two_possible_tables_writes_both() -> TestResult {
    let store = 0xE582_1004;
    let both = found(&[second(4), store])?;
    assert_eq!(both, (vec![], vec![FIRST + 4, SECOND + 4]));
    let moved = found(&[second(4), 0xE082_2001, store])?;
    assert_eq!(moved, (vec![], vec![FIRST, SECOND]));
    let ways = [
        jump_if_not_equal(BASE + 4, BASE + 12),
        literal(2, BASE + 8, BASE + POOL + 4),
        store,
    ];
    assert_eq!(found(&ways)?, (vec![], vec![FIRST + 4, SECOND + 4]));
    let offsets = found(&[0x0282_2008, store])?;
    assert_eq!(offsets, (vec![], vec![FIRST]));
    Ok(())
}

#[test]
fn a_table_loaded_under_a_condition_is_written() -> TestResult {
    let words = [STORE_R1_AT_R2, 0xE1A0_2003, second(12), 0xE582_1004];
    assert_eq!(found(&words)?, (vec![], vec![FIRST, SECOND + 4]));
    Ok(())
}

#[test]
fn a_base_that_is_replaced_on_every_path_names_nothing() -> TestResult {
    let replaced = found(&[STORE_R1_AT_R2, 0xE3A0_2000, 0xE592_1004])?;
    assert_eq!(replaced, (vec![], vec![FIRST]));
    let sometimes = found(&[STORE_R1_AT_R2, 0x13A0_2000, 0xE592_1004])?;
    assert_eq!(sometimes, (vec![FIRST + 4], vec![FIRST]));
    Ok(())
}

#[test]
fn what_runs_under_a_condition_may_not_run() -> TestResult {
    let called = call_if_not_equal(BASE + 8, BASE + CALLED);
    let words = [PUSH, called, STORE_R1_AT_R2, 0xE8BD_4008];
    assert_eq!(found(&words)?, (vec![], vec![FIRST]));
    let words = [
        0xE92D_4010,
        0xE1A0_4002,
        0x08BD_8010,
        0xE584_1004,
        0xE8BD_4010,
    ];
    assert_eq!(found(&words)?, (vec![], vec![FIRST + 4]));
    Ok(())
}

#[test]
fn a_comparison_is_no_access() -> TestResult {
    let compare = 0xE150_0002;
    let written = found(&[compare, STORE_R1_AT_R2])?;
    assert_eq!(written, (vec![], vec![FIRST]));
    assert_eq!(found(&[compare])?, (vec![FIRST], vec![]));
    Ok(())
}

#[test]
fn a_computed_address_that_is_passed_on_is_read() -> TestResult {
    let stored = [STORE_R1_AT_R2, ADD_R0_R2_R1, 0xE583_0000];
    let stored_among_others = [STORE_R1_AT_R2, 0xE883_0006];
    let returned = [STORE_R1_AT_R2, ADD_R0_R2_R1];
    let system_call = [STORE_R1_AT_R2, 0xEF00_000B];
    let passed = [
        PUSH,
        STORE_R1_AT_R2,
        0xE082_1001,
        call(BASE + 16, BASE + CALLED),
        0xE8BD_4008,
    ];
    let cases = [
        &stored[..],
        &stored_among_others,
        &returned,
        &system_call,
        &passed,
    ];
    for words in cases {
        assert_eq!(found(words)?, (vec![FIRST], vec![FIRST]), "{words:x?}");
    }
    let ignored = [&passed[..4], &[CLEAR_R0], &passed[4..]].concat();
    assert_eq!(found(&ignored)?, (vec![FIRST], vec![FIRST]));
    Ok(())
}

#[test]
fn a_jump_loaded_from_a_table_reads_it() -> TestResult {
    let words = [STORE_R1_AT_R2, 0xE1A0_4002, 0xE3A0_2000, 0xE794_F101];
    assert_eq!(found(&words)?, (vec![FIRST], vec![FIRST]));
    Ok(())
}

fn found_in_thumb(code: &[u16], offset: u32) -> TestResult<(usize, usize)> {
    let load_r2 = 0x4A07;
    let mut words = [&[load_r2], code, &[0x4770]].concat();
    words.resize(16, 0x46C0);
    let mut image = halves(&words);
    image.extend(bytes(&[BASE + 36, 7, 7, 7, 7]));
    let images = [(Module::Arm9, BASE, image, 0)];
    let facts = describe_mode(&images, &[(Module::Arm9, BASE)], Mode::Thumb);
    let function = facts.first().and_then(|facts| facts.functions.first());
    let function = function.ok_or("no function")?;
    let table = place(Module::Arm9, BASE + 36 + offset);
    let count = |places: &[_]| places.iter().filter(|&&found| found == table).count();
    Ok((count(&function.reads), count(&function.writes)))
}

#[test]
fn thumb_code_moves_in_the_table_too() -> TestResult {
    let (store, clear) = (0x6001, 0x2000);
    for (code, expected) in [
        (&[0x1850, store, clear][..], (0, 1)),
        (&[0x1888, store, clear], (0, 1)),
        (&[0x1A50, store, clear], (0, 1)),
        (&[0x4310, store, clear], (0, 1)),
        (&[0x1C10, 0x4388, store, clear], (0, 1)),
        (&[0x1C10, 0x4440, store, clear], (0, 1)),
        (&[0xC20A, 0x6011, clear], (0, 1)),
        (&[0x5099, clear], (0, 1)),
        (&[0x50D1, clear], (0, 1)),
        (&[0xCA0A, clear], (1, 0)),
        (&[0x1A88, store, clear], (1, 0)),
        (&[0x4010, store, clear], (1, 0)),
        (&[0x4350, store, clear], (1, 0)),
        (&[0x6011, 0x1A88, store, clear], (0, 1)),
        (&[0x6011, 0xDF0B, clear], (1, 1)),
    ] {
        assert_eq!(found_in_thumb(code, 0)?, expected, "{code:x?}");
    }
    for (code, expected) in [([0xC20A, 0x6011], (0, 1)), ([0xCA0A, 0x6811], (1, 0))] {
        assert_eq!(found_in_thumb(&code, 8)?, expected, "{code:x?}");
    }
    Ok(())
}

#[test]
fn an_address_next_to_the_code_is_a_table() -> TestResult {
    let words = [
        STORE_R1_AT_R2,
        0xE28F_0F2C,
        0xE080_0001,
        STORE_R1_AT_R0,
        COPY_R0_FROM_R2,
        CLEAR_R0,
    ];
    assert_eq!(found(&words)?, (vec![], vec![FIRST, SECOND]));
    Ok(())
}
