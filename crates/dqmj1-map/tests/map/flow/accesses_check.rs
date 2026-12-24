use std::collections::BTreeSet;

use dqmj1_map::check::check;
use dqmj1_map::files::{accesses_path, write_reading};
use dqmj1_map::flow::{Base, Reach, Reading, Word};
use dqmj1_map::image::Module;

use super::idle;
use crate::check::{Sample, expect, place};
use crate::support::{Scratch, TestResult, refusal};

const FIRST: u32 = 0x0200_0000;
const TABLE: u32 = 0x0200_0010;

pub fn reach(base: Base) -> Reach {
    Reach {
        site: FIRST,
        base,
        steps: Vec::new(),
        offset: 0,
        width: 4,
        signed: None,
        writes: false,
    }
}

fn judged(name: &str, change: impl FnOnce(&mut Sample, &mut Reading)) -> TestResult {
    let mut sample = Sample::new();
    let mut reading = idle(&sample.modules);
    change(&mut sample, &mut reading);
    let scratch = Scratch::new(name)?;
    sample.write(&scratch)?;
    write_reading(scratch.path(), &reading)?;
    check(scratch.path())?;
    Ok(())
}

fn refused(name: &str, reach: Reach) -> TestResult<String> {
    let found = judged(name, |_, reading| {
        reading.accesses[0].functions[0].accesses = vec![reach];
    });
    match found {
        Ok(()) => Err("accepted".into()),
        Err(reason) => Ok(reason.to_string()),
    }
}

#[test]
fn an_access_has_the_shape_of_an_instruction() {
    let known = reach(Base::Unknown);
    let cases = [
        (
            Reach {
                site: FIRST + 8,
                ..known.clone()
            },
            "outside its function",
        ),
        (
            Reach {
                site: FIRST + 2,
                ..known.clone()
            },
            "outside its function",
        ),
        (
            Reach {
                width: 3,
                ..known.clone()
            },
            "no instruction has this width",
        ),
        (
            Reach {
                signed: Some(true),
                ..known.clone()
            },
            "only a load of a part of a word has a sign",
        ),
        (
            Reach {
                width: 1,
                ..known.clone()
            },
            "only a load of a part of a word has a sign",
        ),
        (
            Reach {
                steps: vec![8, 4],
                ..known
            },
            "steps are not sorted",
        ),
    ];
    for (reach, reason) in cases {
        expect(refused("access-shape", reach), reason);
    }
}

#[test]
fn a_base_agrees_with_the_facts_and_the_flow() {
    let cases = [
        (
            Base::Argument(Word::Register(0)),
            "its base is no argument of flow.json",
        ),
        (
            Base::Fixed(place(Module::Arm9, TABLE)),
            "facts.json does not name its address",
        ),
        (
            Base::Result(Some(place(Module::Arm9, FIRST + 8))),
            "its base comes from a function that is not called",
        ),
    ];
    for (base, reason) in cases {
        expect(refused("access-base", reach(base)), reason);
    }
    let unread = judged("access-result", |sample, reading| {
        let callee = place(Module::Arm9, FIRST + 8);
        sample.first().functions[0].calls = vec![callee];
        reading.accesses[0].functions[0].accesses = vec![reach(Base::Result(Some(callee)))];
    });
    let unread = unread.map_or_else(|reason| Ok(reason.to_string()), |()| Ok(String::new()));
    expect(unread, "its base is a result that flow.json says unread");
}

#[test]
fn an_access_that_the_facts_and_the_flow_know_is_accepted() -> TestResult {
    judged("access-known", |sample, reading| {
        sample.first().functions[0].reads = vec![place(Module::Arm9, TABLE)];
        reading.flows[0].functions[0].arguments = BTreeSet::from([Word::Register(0)]);
        let mut accesses = vec![
            reach(Base::Fixed(place(Module::Arm9, TABLE))),
            reach(Base::Argument(Word::Register(0))),
        ];
        accesses.sort();
        reading.accesses[0].functions[0].accesses = accesses;
    })
}

#[test]
fn a_list_of_accesses_is_complete_and_in_its_place() -> TestResult {
    let sample = Sample::new();
    let scratch = Scratch::new("access-file")?;
    sample.write(&scratch)?;
    let mut reading = idle(&sample.modules);
    drop(reading.accesses[1].functions.pop());
    write_reading(scratch.path(), &reading)?;
    expect(
        refusal(check(scratch.path())),
        "accesses.json does not hold the functions of facts.json",
    );
    std::fs::remove_file(accesses_path(scratch.path(), Module::Overlay2))?;
    expect(refusal(check(scratch.path())), "accesses.json");
    Ok(())
}
