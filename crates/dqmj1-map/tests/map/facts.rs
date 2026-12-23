use dqmj1_map::decode::Mode;
use dqmj1_map::facts::{Atlas, Facts, Place, Span, build, sign};
use dqmj1_map::image::{Image, Module};
use dqmj1_map::survey::{Evidence, Seed, survey};

use crate::assembly::{
    CALL_R1, CLEAR_R0, LOAD_R1_FROM_R0, POP, PUSH, RETURN, STORE_R1_AT_R0, bytes, call, halves,
    jump, jump_if_equal, literal, literal_if_equal,
};
use crate::support::TestResult;

pub const BASE: u32 = 0x0200_0800;
pub const HIGH: u32 = 0x0218_0000;

pub fn describe(images: &[(Module, u32, Vec<u8>, u32)], entries: &[(Module, u32)]) -> Vec<Facts> {
    describe_mode(images, entries, Mode::Arm)
}

pub fn describe_mode(
    images: &[(Module, u32, Vec<u8>, u32)],
    entries: &[(Module, u32)],
    mode: Mode,
) -> Vec<Facts> {
    let images = images.iter().map(|(module, address, bytes, zeroed)| Image {
        module: *module,
        address: *address,
        bytes,
        zeroed: *zeroed,
    });
    let seeds = entries.iter().map(|&(module, address)| Seed {
        module,
        address,
        mode,
        evidence: Evidence::Entry,
        origin: address,
    });
    build(&survey(images.collect(), &seeds.collect::<Vec<_>>()), &[])
}

pub fn single(words: &[u32], zeroed: u32) -> TestResult<Facts> {
    let images = [(Module::Arm9, BASE, bytes(words), zeroed)];
    let mut facts = describe(&images, &[(Module::Arm9, BASE)]);
    facts.pop().ok_or_else(|| "no module".into())
}

pub const fn place(module: Module, address: u32) -> Place {
    Place {
        module: Some(module),
        address,
    }
}

#[test]
fn a_target_that_the_caller_may_have_set_is_unknown() -> TestResult {
    let words = [
        PUSH,
        literal_if_equal(1, BASE + 4, BASE + 16),
        CALL_R1,
        POP,
        BASE + 20,
        RETURN,
    ];
    let facts = single(&words, 0)?;
    let function = facts.functions.first().ok_or("no function")?;
    assert_eq!(function.calls, []);
    assert_eq!(function.indirect_calls, [BASE + 8]);
    Ok(())
}

#[test]
fn the_memory_of_the_arm7_holds_tables() -> TestResult {
    let base = 0x037F_8000;
    let words = [
        literal(0, base, base + 12),
        STORE_R1_AT_R0,
        RETURN,
        base + 16,
        7,
    ];
    let images = [(Module::Arm7Wram, base, bytes(&words), 0)];
    let facts = describe(&images, &[(Module::Arm7Wram, base)]);
    let function = facts.first().and_then(|facts| facts.functions.first());
    let function = function.ok_or("no function")?;
    assert_eq!(function.writes, [place(Module::Arm7Wram, base + 16)]);
    Ok(())
}

#[test]
fn reads_writes_and_indirect_calls() -> TestResult {
    let words = [
        PUSH,
        literal(0, BASE + 4, BASE + 32),
        LOAD_R1_FROM_R0,
        CALL_R1,
        literal(0, BASE + 16, BASE + 36),
        STORE_R1_AT_R0,
        CLEAR_R0,
        POP,
        BASE + 44,
        BASE + 48,
        7,
        8,
    ];
    let facts = single(&words, 16)?;
    let function = facts.functions.first().ok_or("no function")?;
    assert_eq!(function.reads, [place(Module::Arm9, BASE + 44)]);
    assert_eq!(function.writes, [place(Module::Arm9, BASE + 48)]);
    assert_eq!(function.indirect_calls, [BASE + 12]);
    assert_eq!(function.calls, []);
    Ok(())
}

#[test]
fn bytes_that_nothing_refers_to_stay_unattributed() -> TestResult {
    let words = [
        literal(0, BASE, BASE + 12),
        LOAD_R1_FROM_R0,
        RETURN,
        BASE + 20,
        7,
        8,
        9,
    ];
    let facts = single(&words, 0)?;
    let span = |address, size| Span { address, size };
    assert_eq!(facts.unattributed, [span(BASE + 16, 4)]);
    assert_eq!(facts.data, [span(BASE + 20, 8)]);
    Ok(())
}

#[test]
fn data_that_points_to_data_splits_it() -> TestResult {
    let words = [
        literal(0, BASE, BASE + 12),
        LOAD_R1_FROM_R0,
        RETURN,
        BASE + 16,
        BASE + 24,
        1,
        2,
    ];
    let facts = single(&words, 0)?;
    let starts: Vec<u32> = facts.data.iter().map(|span| span.address - BASE).collect();
    assert_eq!(starts, [16, 24]);
    Ok(())
}

#[test]
fn pointers_are_followed_until_nothing_new_appears() -> TestResult {
    let words = [
        literal(0, BASE, BASE + 12),
        LOAD_R1_FROM_R0,
        RETURN,
        BASE + 28,
        1,
        BASE + 16,
        2,
        BASE + 20,
    ];
    let facts = single(&words, 0)?;
    let starts: Vec<u32> = facts.data.iter().map(|span| span.address - BASE).collect();
    assert_eq!((starts, facts.unattributed), (vec![16, 20, 28], Vec::new()));
    Ok(())
}

#[test]
fn falling_into_the_next_function_is_a_call() -> TestResult {
    let words = [
        PUSH,
        call(BASE + 4, BASE + 16),
        call(BASE + 8, BASE + 12),
        CLEAR_R0,
        RETURN,
    ];
    let facts = single(&words, 0)?;
    let second = facts.functions.get(1).ok_or("no function")?;
    assert_eq!((second.span.address, second.span.size), (BASE + 12, 4));
    assert_eq!(second.calls, [place(Module::Arm9, BASE + 16)]);
    Ok(())
}

#[test]
fn a_call_that_never_returns_does_not_fall_into_the_next_function() -> TestResult {
    let words = [
        PUSH,
        call(BASE + 4, BASE + 12),
        call(BASE + 8, BASE + 16),
        RETURN,
        jump(BASE + 16, BASE + 16),
    ];
    let facts = single(&words, 0)?;
    let function = facts.functions.first().ok_or("no function")?;
    let expected = [BASE + 12, BASE + 16].map(|address| place(Module::Arm9, address));
    assert_eq!(
        (function.span.size, function.calls.as_slice()),
        (12, &expected[..])
    );
    let next = facts.functions.get(1).ok_or("no function")?;
    assert_eq!(next.span.address, BASE + 12);
    Ok(())
}

#[test]
fn a_pointer_given_to_a_call_is_read() -> TestResult {
    let words = [
        PUSH,
        literal(0, BASE + 4, BASE + 24),
        LOAD_R1_FROM_R0,
        0xE280_0004,
        call(BASE + 16, BASE + 28),
        POP,
        BASE + 36,
        LOAD_R1_FROM_R0,
        RETURN,
        7,
        8,
    ];
    let facts = single(&words, 0)?;
    let function = facts.functions.first().ok_or("no function")?;
    let expected = [BASE + 36, BASE + 40].map(|address| place(Module::Arm9, address));
    assert_eq!(function.reads, expected);
    Ok(())
}

#[test]
fn code_that_nothing_reaches_inside_a_function_is_part_of_it() -> TestResult {
    let words = [PUSH, jump(BASE + 4, BASE + 12), CLEAR_R0, POP];
    let facts = single(&words, 0)?;
    let sizes: Vec<u32> = facts
        .functions
        .iter()
        .map(|found| found.span.size)
        .collect();
    assert_eq!(
        (sizes, facts.data, facts.unattributed),
        (vec![16], vec![], vec![])
    );
    Ok(())
}

#[test]
fn a_register_that_a_call_may_change_is_unknown_after_it() -> TestResult {
    let words = [
        PUSH,
        literal(0, BASE + 4, BASE + 20),
        call(BASE + 8, BASE + 24),
        0xE590_1004,
        POP,
        BASE + 28,
        RETURN,
        7,
        8,
    ];
    let facts = single(&words, 0)?;
    let function = facts.functions.first().ok_or("no function")?;
    assert_eq!(function.reads, [place(Module::Arm9, BASE + 28)]);
    Ok(())
}

#[test]
fn a_register_set_on_two_paths_holds_either_address_after_them() -> TestResult {
    let words = [
        literal(0, BASE, BASE + 24),
        0xE351_0000,
        jump_if_equal(BASE + 8, BASE + 16),
        literal(0, BASE + 12, BASE + 28),
        0xE590_1004,
        RETURN,
        BASE + 32,
        BASE + 40,
        1,
        2,
        3,
        4,
    ];
    let facts = single(&words, 0)?;
    let function = facts.functions.first().ok_or("no function")?;
    let expected = [32, 36, 40, 44].map(|offset| place(Module::Arm9, BASE + offset));
    assert_eq!(function.reads, expected);
    Ok(())
}

#[test]
fn a_jump_into_a_function_names_the_function() -> TestResult {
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
    let facts = single(&words, 0)?;
    let jumping = facts.functions.get(1).ok_or("no function")?;
    assert_eq!(jumping.calls, [place(Module::Arm9, BASE + 20)]);
    Ok(())
}

#[test]
fn a_call_into_the_overlays_names_one_only_when_no_other_fits() -> TestResult {
    let resident = [PUSH, call(BASE + 4, HIGH), call(BASE + 8, HIGH + 12), POP];
    let first = [PUSH, call(HIGH + 4, HIGH + 12), POP, RETURN];
    let second = [PUSH, CLEAR_R0, CLEAR_R0, CLEAR_R0, POP];
    let facts = describe(
        &[
            (Module::Arm9, BASE, bytes(&resident), 0),
            (Module::Overlay0, HIGH, bytes(&first), 0),
            (Module::Overlay1, HIGH, bytes(&second), 0),
        ],
        &[
            (Module::Arm9, BASE),
            (Module::Overlay0, HIGH),
            (Module::Overlay1, HIGH),
        ],
    );
    let function = facts.first().and_then(|facts| facts.functions.first());
    let unknown = Place {
        module: None,
        address: HIGH,
    };
    let expected = [unknown, place(Module::Overlay0, HIGH + 12)];
    assert_eq!(function.ok_or("no function")?.calls, expected);
    Ok(())
}

#[test]
fn the_signature_ignores_addresses_and_nothing_else() -> TestResult {
    let sample = |padding: usize, value: u32, constant: u32| -> TestResult<String> {
        let shift = u32::try_from(padding * 4)?;
        let start = BASE + 8;
        let mut words = vec![jump(BASE, BASE), 0, PUSH];
        words.extend([
            call(start + 4, start + 28 + shift),
            literal(0, start + 8, start + 20),
            literal(1, start + 12, start + 24),
            POP,
            value + shift,
            constant,
        ]);
        words.extend(vec![0; padding]);
        words.extend([RETURN, 5]);
        let images = [(Module::Arm9, BASE, bytes(&words), 0)];
        let facts = describe(&images, &[(Module::Arm9, start)]);
        let functions = facts.first().ok_or("no module")?.functions.iter();
        let mut functions = functions.filter(|function| function.span.address == start);
        let function = functions.next();
        Ok(function.ok_or("no function")?.signature.clone())
    };
    let data = BASE + 40;
    assert_eq!(sample(0, data, 77)?, sample(3, data, 77)?);
    assert_ne!(sample(0, data, 77)?, sample(0, data, 78)?);
    Ok(())
}

#[test]
fn a_register_that_any_call_changes_is_unknown_after_it() -> TestResult {
    let words = [
        PUSH,
        literal(12, BASE + 4, BASE + 20),
        call(BASE + 8, BASE + 24),
        0xE59C_0004,
        POP,
        BASE + 28,
        RETURN,
        7,
        8,
    ];
    let facts = single(&words, 0)?;
    let function = facts.functions.first().ok_or("no function")?;
    assert_eq!(function.reads, [place(Module::Arm9, BASE + 28)]);
    Ok(())
}

#[test]
fn a_literal_loaded_under_a_condition_adds_an_address() -> TestResult {
    let words = [
        literal(0, BASE, BASE + 16),
        0x059F_0008,
        0xE590_1004,
        RETURN,
        BASE + 24,
        BASE + 32,
        1,
        2,
        3,
        4,
    ];
    let facts = single(&words, 0)?;
    let function = facts.functions.first().ok_or("no function")?;
    let expected = [24, 28, 32, 36].map(|offset| place(Module::Arm9, BASE + offset));
    assert_eq!(function.reads, expected);
    Ok(())
}

#[test]
fn a_load_of_two_words_keeps_both_in_the_function() -> TestResult {
    let words = [0xE1CF_00D0, RETURN, 7, 8];
    let facts = single(&words, 0)?;
    let sizes: Vec<u32> = facts
        .functions
        .iter()
        .map(|found| found.span.size)
        .collect();
    assert_eq!(sizes, [16]);
    Ok(())
}

#[test]
fn the_filler_of_the_secure_area_is_not_data() -> TestResult {
    let start = 0x0200_0000;
    let mut words = vec![7; 0x200];
    let code = start + 0x800;
    words.extend([
        literal(0, code, code + 12),
        LOAD_R1_FROM_R0,
        RETURN,
        start + 0x10,
    ]);
    let images = [(Module::Arm9, start, bytes(&words), 0)];
    let facts = describe(&images, &[(Module::Arm9, code)]);
    let facts = facts.first().ok_or("no module")?;
    let function = facts.functions.first().ok_or("no function")?;
    assert_eq!((function.reads.len(), facts.data.len()), (0, 0));
    Ok(())
}

#[test]
fn a_thumb_call_is_masked_whole() -> TestResult {
    let sample = |padding: usize| -> TestResult<String> {
        let target = 8 + 2 * u16::try_from(padding)?;
        let mut code = halves(&[0xB500, 0xF000, 0xF800 | (target - 6) >> 1, 0xBD00]);
        code.extend(halves(&vec![0; padding]));
        code.extend(halves(&[0x4770, 0]));
        let images = [(Module::Arm9, BASE, code, 0)];
        let facts = describe_mode(&images, &[(Module::Arm9, BASE)], Mode::Thumb);
        let function = facts.first().and_then(|facts| facts.functions.first());
        Ok(function.ok_or("no function")?.signature.clone())
    };
    assert_eq!(sample(0)?, sample(300)?);
    Ok(())
}

#[test]
fn the_same_bytes_in_two_modes_have_two_signatures() -> TestResult {
    let code = halves(&[0x4770, 0xE12F]);
    let image = Image {
        module: Module::Arm9,
        address: BASE,
        bytes: &code,
        zeroed: 0,
    };
    let seed = Seed {
        module: Module::Arm9,
        address: BASE,
        mode: Mode::Thumb,
        evidence: Evidence::Entry,
        origin: BASE,
    };
    let territories = survey(vec![image], &[seed]);
    let atlas = Atlas {
        territories: &territories,
    };
    let territory = territories.first().ok_or("no module")?;
    let mut function = territory.functions.get(&BASE).ok_or("no function")?.clone();
    let span = Span {
        address: BASE,
        size: 2,
    };
    let thumb = sign(atlas, territory, &function, span);
    function.body.mode = Mode::Arm;
    assert_ne!(thumb, sign(atlas, territory, &function, span));
    Ok(())
}

#[test]
fn facts_survive_their_text() -> TestResult {
    let facts = single(&[PUSH, CLEAR_R0, POP], 4)?;
    assert_eq!(Facts::read(&facts.to_value()), Some(facts));
    Ok(())
}
