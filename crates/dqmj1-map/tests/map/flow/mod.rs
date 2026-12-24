mod accesses;
mod accesses_check;
mod arguments;
mod check;
mod reach;
mod results;
mod settles;

pub use accesses_check::reach;

use std::collections::BTreeSet;

use dqmj1_map::decode::Mode;
use dqmj1_map::facts::Facts;
use dqmj1_map::flow::{
    Answer, FunctionAccesses, FunctionFlow, Left, MODULES, ModuleAccesses, ModuleFlow, Reading,
    read,
};
use dqmj1_map::image::{Image, Module};
use dqmj1_map::survey::{Evidence, Seed, Survey, survey};

use crate::assembly::bytes;
use crate::facts::BASE;
use crate::support::TestResult;

type Code<'a> = (Module, u32, &'a [u32]);

pub fn idle(modules: &[Facts]) -> Reading {
    let modules = modules.iter();
    let modules = modules.filter(|facts| MODULES.contains(&facts.module));
    let mut reading = Reading {
        flows: Vec::new(),
        accesses: Vec::new(),
    };
    for facts in modules {
        let starts = facts.functions.iter().map(|function| function.span.address);
        let module = facts.module;
        reading.flows.push(ModuleFlow {
            module,
            functions: starts.clone().map(empty).collect(),
        });
        let functions = starts.map(|address| FunctionAccesses {
            address,
            accesses: Vec::new(),
        });
        reading.accesses.push(ModuleAccesses {
            module,
            functions: functions.collect(),
        });
    }
    reading
}

fn empty(address: u32) -> FunctionFlow {
    FunctionFlow {
        address,
        arguments: BTreeSet::new(),
        uncertain: Vec::new(),
        unusual: BTreeSet::new(),
        result: Left::default(),
        result_read: Answer::No,
        result_high: Left::default(),
        result_high_read: Answer::No,
        jumps: Vec::new(),
        unreached: Vec::new(),
    }
}

fn flows_of(images: &[Code<'_>], entries: &[(Module, u32)]) -> Vec<Vec<FunctionFlow>> {
    let modules = read_of(images, entries).flows.into_iter();
    modules.map(|module| module.functions).collect()
}

fn read_of(images: &[Code<'_>], entries: &[(Module, u32)]) -> Reading {
    let codes: Vec<Vec<u8>> = images.iter().map(|(_, _, words)| bytes(words)).collect();
    let images = images.iter().zip(&codes);
    let images = images.map(|((module, address, _), bytes)| image(*module, *address, bytes));
    read_all(Mode::Arm, images.collect(), entries)
}

const fn image(module: Module, address: u32, bytes: &[u8]) -> Image<'_> {
    Image {
        module,
        address,
        bytes,
        zeroed: 0,
    }
}

fn read_all(mode: Mode, images: Vec<Image<'_>>, entries: &[(Module, u32)]) -> Reading {
    let seeds = entries.iter().map(|&(module, address)| Seed {
        module,
        address,
        mode,
        evidence: Evidence::Entry,
        origin: address,
    });
    let survey = Survey {
        territories: survey(images, &seeds.collect::<Vec<_>>()),
        tables: Vec::new(),
    };
    read(&survey)
}

fn read_in(mode: Mode, bytes: &[u8]) -> Reading {
    let images = vec![image(Module::Arm9, BASE, bytes)];
    read_all(mode, images, &[(Module::Arm9, BASE)])
}

fn bytes_of(code: &str) -> Vec<u8> {
    let groups = code.split_whitespace();
    let bytes = groups.flat_map(|group| {
        let value = u32::from_str_radix(group, 16).unwrap_or(u32::MAX);
        let bytes = value.to_le_bytes();
        bytes.into_iter().take(group.len() / 2)
    });
    bytes.collect()
}

fn functions_in(mode: Mode, bytes: &[u8]) -> TestResult<Vec<FunctionFlow>> {
    let mut modules = read_in(mode, bytes).flows;
    Ok(modules.pop().ok_or("no module")?.functions)
}

fn functions_of(words: &[u32]) -> TestResult<Vec<FunctionFlow>> {
    functions_in(Mode::Arm, &bytes(words))
}

fn functions(code: &str) -> TestResult<Vec<FunctionFlow>> {
    functions_in(Mode::Arm, &bytes_of(code))
}

fn first(code: &str) -> TestResult<FunctionFlow> {
    Ok(functions(code)?.into_iter().next().ok_or("no function")?)
}

fn thumb(code: &str) -> TestResult<FunctionFlow> {
    let functions = functions_in(Mode::Thumb, &bytes_of(code))?;
    Ok(functions.into_iter().next().ok_or("no function")?)
}

fn received(flow: &FunctionFlow) -> String {
    let read = flow.arguments.iter().map(ToString::to_string);
    let doubted = flow.uncertain.iter();
    let doubted = doubted.map(|(word, reason)| format!("{word}? {reason}"));
    read.chain(doubted).collect::<Vec<_>>().join(", ")
}
