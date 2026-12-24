use std::fs;

use dqmj1_map::check::{check, check_reading_against};
use dqmj1_map::files::{flow_path, write_reading};
use dqmj1_map::flow::{Answer, FunctionFlow, Island, Kind, ModuleFlow, Nature, Table, Word};
use dqmj1_map::image::Module;

use super::idle;
use crate::check::{NOTE, Sample, expect};
use crate::support::{Scratch, TestResult, refusal};

const FIRST: u32 = 0x0200_0000;

fn judged(name: &str, change: impl FnOnce(&mut Vec<ModuleFlow>)) -> TestResult<String> {
    let mut sample = Sample::new();
    sample.annotate(Module::Arm9, &[NOTE]);
    let mut reading = idle(&sample.modules);
    change(&mut reading.flows);
    let scratch = Scratch::new(name)?;
    sample.write(&scratch)?;
    write_reading(scratch.path(), &reading)?;
    refusal(check(scratch.path()))
}

fn altered(name: &str, change: impl FnOnce(&mut FunctionFlow)) -> TestResult<String> {
    judged(name, |flows| change(&mut flows[0].functions[0]))
}

fn island(address: u32, size: u32, nature: Nature) -> Island {
    Island {
        address,
        size,
        nature,
    }
}

#[test]
fn a_flow_holds_the_functions_of_the_facts() {
    let reason = "does not hold the functions of facts.json";
    expect(
        judged("flow-functions", |flows| drop(flows[0].functions.pop())),
        reason,
    );
    expect(
        judged("flow-functions", |flows| flows[0].functions[0].address += 4),
        reason,
    );
}

#[test]
fn an_argument_is_read_or_uncertain_and_not_both() {
    let doubt = |register| (Word::Register(register), "stack slot".to_owned());
    expect(
        altered("flow-arguments", |flow| {
            flow.arguments.insert(Word::Register(3));
            flow.uncertain.push(doubt(3));
        }),
        "both read and uncertain",
    );
    expect(
        altered("flow-arguments", |flow| {
            flow.uncertain.extend([doubt(3), doubt(1)]);
        }),
        "uncertain_arguments are not sorted",
    );
    expect(
        altered("flow-arguments", |flow| {
            flow.uncertain.push((Word::Register(1), "maybe".to_owned()));
        }),
        "breaks enum",
    );
    expect(
        altered("flow-arguments", |flow| {
            flow.result.words.extend([Word::Register(2)]);
        }),
        "copies a register that is no argument",
    );
}

#[test]
fn a_result_is_read_by_a_caller_that_exists() {
    expect(
        altered("flow-results", |flow| flow.result_read = Answer::Yes),
        "nothing calls it",
    );
    expect(
        altered("flow-results", |flow| {
            flow.result_high.kinds.extend([Kind::Word]);
        }),
        "no caller reads it",
    );
}

#[test]
fn a_jump_table_lies_in_its_function() {
    let table = |address, first, cases| Table {
        address,
        cases,
        first,
        lowest: 0,
    };
    let reason = "a jump table is outside or away from its jump";
    for wrong in [
        table(FIRST, FIRST + 8, 1),
        table(FIRST - 8, FIRST, 1),
        table(FIRST, FIRST + 4, 1),
        table(FIRST, FIRST + 8, u32::MAX),
    ] {
        expect(altered("flow-jumps", |flow| flow.jumps.push(wrong)), reason);
    }
}

#[test]
fn unreached_bytes_of_the_game_have_a_name() {
    let epilogue = |address, size| island(address, size, Nature::Epilogue);
    expect(
        altered("flow-unreached", |flow| {
            flow.unreached.push(island(FIRST + 4, 4, Nature::Unknown));
        }),
        "unreached bytes of the game have no name",
    );
    for wrong in [
        vec![epilogue(FIRST + 4, 8)],
        vec![epilogue(FIRST + 4, 4), epilogue(FIRST, 4)],
        vec![epilogue(FIRST - 4, 4)],
    ] {
        expect(
            altered("flow-unreached", |flow| flow.unreached = wrong),
            "overlap or lie outside",
        );
    }
}

#[test]
fn a_missing_misplaced_or_edited_flow_is_refused() -> TestResult {
    let sample = Sample::new();
    let scratch = Scratch::new("flow-file")?;
    sample.write(&scratch)?;
    let path = flow_path(scratch.path(), Module::Overlay1);
    let written = fs::read_to_string(&path)?;
    check(scratch.path())?;
    check_reading_against(scratch.path(), &idle(&sample.modules))?;
    let edited = written.replace("\"result_read\": \"no\"", "\"result_read\": \"uncertain\"");
    for (text, reason) in [
        (edited.as_str(), "flow.json line 5 differs from the ROM"),
        ("", "flow.json line 1 differs from the ROM"),
    ] {
        fs::write(&path, text)?;
        expect(
            refusal(check_reading_against(
                scratch.path(),
                &idle(&sample.modules),
            )),
            reason,
        );
    }
    expect(refusal(check(scratch.path())), "flow.json: line 1");
    fs::write(&path, written.replace("overlay1", "overlay0"))?;
    expect(refusal(check(scratch.path())), "describes another module");
    fs::remove_file(&path)?;
    expect(refusal(check(scratch.path())), "flow.json");
    fs::write(&path, &written)?;
    fs::write(flow_path(scratch.path(), Module::Arm7), written)?;
    expect(
        refusal(check(scratch.path())),
        "arm7: flow.json is not part of the map",
    );
    Ok(())
}
