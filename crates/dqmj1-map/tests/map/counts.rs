use dqmj1_map::decode::Mode;
use dqmj1_map::files::facts_of;
use dqmj1_map::image::{Image, Module};
use dqmj1_map::report::counts;
use dqmj1_map::survey::{Evidence, Seed, Survey, survey};

use crate::assembly::{
    CLEAR_R0, POP, PUSH, RETURN, STORE_R1_AT_R0, bytes, call, jump, literal, literal_if_equal,
};
use crate::facts::BASE;

fn counted(words: &[u32]) -> String {
    let code = bytes(words);
    let image = Image {
        module: Module::Arm9,
        address: BASE,
        bytes: &code,
        zeroed: 0,
    };
    let entry = Seed {
        module: Module::Arm9,
        address: BASE,
        mode: Mode::Arm,
        evidence: Evidence::Entry,
        origin: BASE,
    };
    let survey = Survey {
        territories: survey(vec![image], &[entry]),
        tables: Vec::new(),
    };
    counts(&survey, &facts_of(&survey))
}

#[test]
fn accesses_through_a_base_that_is_not_followed_are_counted() {
    let load_r0_from_stack = 0xE59D_0004;
    let load_r0_from_r0 = 0xE590_0000;
    let words = [
        PUSH,
        STORE_R1_AT_R0,
        load_r0_from_stack,
        STORE_R1_AT_R0,
        STORE_R1_AT_R0,
        literal(0, BASE + 20, BASE + 68),
        load_r0_from_r0,
        STORE_R1_AT_R0,
        load_r0_from_r0,
        call(BASE + 36, BASE + 72),
        0xE580_1004,
        0xE584_1000,
        0xE58D_1000,
        STORE_R1_AT_R0 | 1 << 16,
        0xE08D_0002,
        STORE_R1_AT_R0,
        POP,
        BASE + 76,
        RETURN,
        7,
    ];
    let report = counted(&words);
    let loads = "arm9 loads through_argument=0 through_stack=0 through_memory=1 through_result=0 through_other=0\n";
    let stores = "arm9 stores through_argument=1 through_stack=2 through_memory=1 through_result=1 through_other=2\n";
    assert!(report.contains(loads), "{report}");
    assert!(report.contains(stores), "{report}");
}

#[test]
fn an_access_of_two_possible_origins_is_counted_in_both() {
    let load_r0_from_stack_if_equal = 0x059D_0004;
    let report = counted(&[load_r0_from_stack_if_equal, STORE_R1_AT_R0, RETURN]);
    let stores = "arm9 stores through_argument=1 through_stack=1 through_memory=0 ";
    assert!(report.contains(stores), "{report}");
}

#[test]
fn a_return_that_is_not_taken_reloads_nothing() {
    let copy_r4_from_r0 = 0xE1A0_4000;
    let return_if_equal = 0x08BD_8010;
    let store_r1_at_r4 = 0xE584_1000;
    let words = [
        0xE92D_4010,
        copy_r4_from_r0,
        return_if_equal,
        store_r1_at_r4,
        0xE8BD_8010,
    ];
    let report = counted(&words);
    let stores = "arm9 stores through_argument=1 through_stack=0 ";
    assert!(report.contains(stores), "{report}");
}

#[test]
fn an_access_that_names_a_table_is_not_counted() {
    let words = [
        literal_if_equal(0, BASE, BASE + 12),
        STORE_R1_AT_R0,
        RETURN,
        BASE + 16,
        7,
    ];
    let report = counted(&words);
    let stores = "arm9 stores through_argument=0 ";
    assert!(report.contains(stores), "{report}");
}

#[test]
fn bytes_that_no_path_reaches_are_counted() {
    let hidden = [PUSH, jump(BASE + 4, BASE + 16), 7, CLEAR_R0, POP];
    let report = counted(&hidden);
    assert!(report.contains(" unreached=8 "), "{report}");
    let report = counted(&[PUSH, CLEAR_R0, POP]);
    assert!(report.contains(" unreached=0 "), "{report}");
}
