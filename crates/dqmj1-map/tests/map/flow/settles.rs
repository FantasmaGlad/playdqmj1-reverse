use std::sync::mpsc::channel;
use std::thread;
use std::time::Duration;

use dqmj1_map::files::with_survey;
use dqmj1_map::flow::{FunctionFlow, Kind, Word, read};
use dqmj1_map::image::Module;
use playdqmj1_core::nds::Region;

use super::{functions_of, received};
use crate::assembly::RETURN;
use crate::support::TestResult;

const SPILLS: u32 = 70;
const STORE_R5: u32 = 0xE58D_5000;
const STORE_R4: u32 = 0xE58D_4000;
const LOAD_R4: u32 = 0xE59D_4000;
const OPENING: [u32; 7] = [
    0xE92D_4FF0,
    0xE24D_DB01,
    0xE590_9004,
    0xE590_5000,
    0xE085_5189,
    0xE3A0_7000,
    0xE3A0_6000,
];
const BETWEEN: [u32; 4] = [0xE58D_1118, 0xE359_0000, 0x11A0_5001, 0x1A00_008E];
const CLOSING: [u32; 9] = [
    0xE59D_5000,
    0xE1A0_6005,
    0xE086_7189,
    0x8AFF_FFFD,
    0xE590_3000,
    0xE353_0000,
    0x1AFF_FF6C,
    0xE28D_DB01,
    0xE8BD_8FF0,
];
const LIMIT: Duration = Duration::from_secs(60);
const READ_BY_THE_CALLER_OF_ITS_CALLEE: [u32; 3] = [0x021B_257C, 0x021B_2978, 0x021B_3068];

fn two_loops_over_a_long_frame() -> Vec<u32> {
    let stored = (0..SPILLS).map(|slot| STORE_R5 + slot * 4);
    let words = OPENING.into_iter().chain(stored).chain(BETWEEN);
    words.chain(moved_down()).chain(CLOSING).collect()
}

fn moved_down() -> impl Iterator<Item = u32> {
    (0..SPILLS).flat_map(|slot| [LOAD_R4 + (slot + 1) * 4, STORE_R4 + slot * 4])
}

fn a_number_that_a_loop_brings_down() -> Vec<u32> {
    let clear_r5 = 0xE3A0_5000;
    let back = 0x00FF_FFFF & (0_u32.wrapping_sub(SPILLS * 2 + 3));
    let words = [0xE24D_DE12, clear_r5].into_iter();
    let words = words.chain((0..SPILLS).map(|slot| STORE_R5 + slot * 4));
    let words = words.chain([clear_r5 + 5, STORE_R5 + SPILLS * 4]);
    let words = words
        .chain(moved_down())
        .chain([0xE251_1001, 0x1A00_0000 | back]);
    words.chain([0xE59D_0000, 0xE28D_DE12, RETURN]).collect()
}

fn settled(words: Vec<u32>) -> TestResult<FunctionFlow> {
    let (sender, receiver) = channel();
    thread::spawn(move || {
        let first = functions_of(&words).map(|functions| functions.into_iter().next());
        sender.send(first.ok().flatten().map(Box::new))
    });
    Ok(*receiver.recv_timeout(LIMIT)?.ok_or("no function")?)
}

#[test]
fn a_value_that_two_loops_move_settles() -> TestResult {
    let flow = settled(two_loops_over_a_long_frame())?;
    assert_eq!(received(&flow), "r0, r1");
    Ok(())
}

#[test]
fn a_value_that_changes_too_often_may_be_any_word() -> TestResult {
    let kinds = settled(a_number_that_a_loop_brings_down())?.result.kinds;
    assert_eq!(kinds.into_iter().collect::<Vec<_>>(), [Kind::Word]);
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn a_result_that_a_caller_reads_makes_its_argument_read() -> TestResult {
    let path = std::env::var_os("PLAYDQMJ1_ROM_EUR").ok_or("PLAYDQMJ1_ROM_EUR is not set")?;
    let reading = with_survey(path.as_ref(), Region::Eur, |survey| Ok(read(survey)))?;
    let modules = reading.flows.iter();
    let module = modules.filter(|flow| flow.module == Module::Overlay2);
    let functions = module.flat_map(|flow| &flow.functions);
    let read = functions
        .filter(|flow| flow.arguments.contains(&Word::Register(0)))
        .map(|flow| flow.address);
    let read: Vec<u32> = read.collect();
    for address in READ_BY_THE_CALLER_OF_ITS_CALLEE {
        assert!(read.contains(&address), "{address:#x}");
    }
    Ok(())
}
