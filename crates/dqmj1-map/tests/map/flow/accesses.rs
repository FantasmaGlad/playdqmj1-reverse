use dqmj1_map::decode::Mode;
use dqmj1_map::flow::{Base, Reach};

use dqmj1_map::facts::Place;
use dqmj1_map::image::Module;

use super::{bytes_of, read_in, read_of};
use crate::assembly::{LOAD_R1_FROM_R0, POP, PUSH, RETURN, call};
use crate::facts::{BASE, HIGH};
use crate::support::TestResult;

const FIELD: &str = "E1D000B6 E12FFF1E";
const STRIDE: &str = "E3A02F7E E59F3008 E0203291 E1D009F6 E12FFF1E 02000840";
const HALF_STRIDE: &str = "E3A0200C E59F3008 E1003281 E5900000 E12FFF1E 02000840";
const LOOP: &str = "E3A01000 E5801004 E280000C E1500002 BAFFFFFB E12FFF1E";
const POINTER: &str = "E59F0008 E5900000 E5900008 E12FFF1E 02000840";
const RESULT: &str = "E92D4010 EB000001 E5D00001 E8BD8010 E3A00000 E12FFF1E";
const INDEX: &str = "E7900101 E12FFF1E";
const NEGATIVE: &str = "E5100004 E12FFF1E";
const BLOCK: &str = "E890000E E12FFF1E";
const AFTER: &str = "E0D010D1 E1D010D0 E12FFF1E";
const SWAP: &str = "E1020091 E12FFF1E";
const CHAIN: &str = "E5900000 E5900008 E12FFF1E";
const REGISTER: &str = "E3A00301 E1C016B0 E12FFF1E";
const CHOICE: &str = "E3510000 12800004 E5C01000 E12FFF1E";
const STACK: &str = "E92D4010 E52D1004 E28DD004 E8BD8010";
const UNSCALED: &str = "E7D00001 E7D20000 E12FFF1E";
const LATE: &str = "E3A01000 E2803010 E3520000 02803004 E4831004 E1530002 BAFFFFFC E12FFF1E";
const BEFORE: &str = "E3520000 03A03402 159F3008 12433008 E7831100 E12FFF1E 02000000";

fn described(reach: &Reach) -> String {
    let base = match reach.base {
        Base::Fixed(place) => format!("{:#x}", place.address),
        Base::Loaded(place) => format!("*{:#x}", place.address),
        Base::Argument(word) => word.to_string(),
        Base::Result(_) => "result".to_owned(),
        Base::Unknown => "unknown".to_owned(),
    };
    let steps = reach
        .steps
        .iter()
        .fold(String::new(), |known, step| known + &format!(" n*{step}"));
    let kind = match (reach.writes, reach.signed) {
        (true, _) => "store",
        (false, Some(true)) => "signed load",
        (false, _) => "load",
    };
    format!("{kind} {} at {base}{steps} {:+}", reach.width, reach.offset)
}

fn expect(cases: &[(&str, &[&str])]) -> TestResult {
    for (code, expected) in cases {
        let modules = read_in(Mode::Arm, &bytes_of(code)).accesses;
        let first = modules.first().and_then(|module| module.functions.first());
        let first = first.ok_or("no function")?;
        let found: Vec<String> = first.accesses.iter().map(described).collect();
        assert_eq!(found, *expected, "{code}");
    }
    Ok(())
}

#[test]
fn an_access_has_its_base_and_its_distance() -> TestResult {
    expect(&[
        (FIELD, &["load 2 at r0 +6"]),
        (NEGATIVE, &["load 4 at r0 -4"]),
        (
            POINTER,
            &["load 4 at 0x2000840 +0", "load 4 at *0x2000840 +8"],
        ),
        (RESULT, &["load 1 at result +1"]),
        (CHAIN, &["load 4 at r0 +0", "load 4 at unknown +8"]),
        (REGISTER, &["store 2 at 0x4000060 +0"]),
        (CHOICE, &["store 1 at r0 +0", "store 1 at r0 +4"]),
    ])
}

#[test]
fn an_index_gives_the_size_of_what_it_counts() -> TestResult {
    expect(&[
        (STRIDE, &["signed load 2 at 0x2000840 n*504 +150"]),
        (HALF_STRIDE, &["load 4 at 0x2000840 n*12 +0"]),
        (INDEX, &["load 4 at r0 n*4 +0"]),
        (LOOP, &["store 4 at r0 n*12 +4"]),
        (LATE, &["store 4 at r0 n*4 +4"]),
        (BEFORE, &["store 4 at 0x2000000 n*4 -8"]),
    ])
}

#[test]
fn an_index_that_is_not_followed_may_be_any_distance() -> TestResult {
    expect(&[(UNSCALED, &["load 1 at unknown +0", "load 1 at r2 n*1 +0"])])
}

#[test]
fn an_instruction_that_moves_several_words_is_one_access() -> TestResult {
    expect(&[
        (BLOCK, &["load 12 at r0 +0"]),
        (AFTER, &["signed load 1 at r0 +0", "signed load 1 at r0 +1"]),
        (SWAP, &["load 4 at r2 +0", "store 4 at r2 +0"]),
        (STACK, &[]),
    ])
}

#[test]
fn a_result_that_several_overlays_give_belongs_to_none() {
    let caller = [PUSH, call(BASE + 4, HIGH), LOAD_R1_FROM_R0, POP];
    let answer = [0xE3A0_0000, RETURN];
    let images = [
        (Module::Arm9, BASE, &caller[..]),
        (Module::Overlay0, HIGH, &answer),
        (Module::Overlay1, HIGH, &answer),
    ];
    let entries = images.map(|(module, address, _)| (module, address));
    let modules = read_of(&images, &entries).accesses;
    let bases = modules[0].functions[0]
        .accesses
        .iter()
        .map(|reach| reach.base);
    let shared = Place {
        module: None,
        address: HIGH,
    };
    assert_eq!(bases.collect::<Vec<_>>(), [Base::Result(Some(shared))]);
}
