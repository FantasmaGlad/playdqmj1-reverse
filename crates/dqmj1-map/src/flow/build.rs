use std::collections::BTreeSet;

use super::accesses::{ModuleAccesses, accesses};
use super::form::Word;
use super::local::Demand;
use super::solve::{Left, Node, solve};
use super::tables::{Table, tables};
use super::unreached::{Island, islands};
use crate::image::Module;
use crate::survey::{Function, Survey};

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Answer {
    No,
    Uncertain,
    Yes,
}

impl Answer {
    const ALL: [Self; 3] = [Self::No, Self::Uncertain, Self::Yes];

    pub const fn name(self) -> &'static str {
        match self {
            Self::No => "no",
            Self::Uncertain => "uncertain",
            Self::Yes => "yes",
        }
    }

    pub fn named(name: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|answer| answer.name() == name)
    }

    const fn of(demand: Demand) -> Self {
        if demand.is_read() {
            Self::Yes
        } else if demand.is_none() {
            Self::No
        } else {
            Self::Uncertain
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FunctionFlow {
    pub address: u32,
    pub arguments: BTreeSet<Word>,
    pub uncertain: Vec<(Word, String)>,
    pub unusual: BTreeSet<Word>,
    pub result: Left,
    pub result_read: Answer,
    pub result_high: Left,
    pub result_high_read: Answer,
    pub jumps: Vec<Table>,
    pub unreached: Vec<Island>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ModuleFlow {
    pub module: Module,
    pub functions: Vec<FunctionFlow>,
}

pub const MODULES: [Module; 5] = [
    Module::Arm9,
    Module::Arm9Itcm,
    Module::Overlay0,
    Module::Overlay1,
    Module::Overlay2,
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Reading {
    pub flows: Vec<ModuleFlow>,
    pub accesses: Vec<ModuleAccesses>,
}

pub fn read(survey: &Survey<'_>) -> Reading {
    let nodes = solve(survey, &MODULES);
    let territories = survey.territories.iter();
    let known = territories.filter(|territory| MODULES.contains(&territory.image.module));
    let mut reading = Reading {
        flows: Vec::new(),
        accesses: Vec::new(),
    };
    for territory in known {
        let module = territory.image.module;
        let functions = territory.functions.iter().filter_map(|(&entry, function)| {
            let mut found = describe(function, nodes.get(&(module, entry))?);
            found.unreached = islands(&territory.image, &function.body);
            Some(found)
        });
        reading.flows.push(ModuleFlow {
            module,
            functions: functions.collect(),
        });
        let entries = territory.functions.keys();
        let functions =
            entries.map(|&entry| accesses(&survey.territories, (module, entry), &nodes));
        reading.accesses.push(ModuleAccesses {
            module,
            functions: functions.collect(),
        });
    }
    reading
}

fn describe(function: &Function, node: &Node) -> FunctionFlow {
    let words = &node.local.words;
    let read = words.iter().filter(|(_, demand)| demand.is_read());
    let read = read.map(|(word, _)| *word);
    let (unusual, arguments) = read.partition(|word| word.is_unusual());
    let uncertain = words.iter().filter(|(_, demand)| !demand.is_read());
    let uncertain = uncertain.filter_map(|(word, demand)| Some((*word, demand.reason()?.into())));
    let [low, high] = node.results.map(Answer::of);
    let [result, result_high] = node.left.clone();
    let result_high = if high == Answer::No {
        Left::default()
    } else {
        result_high
    };
    FunctionFlow {
        address: function.body.entry,
        arguments,
        unusual,
        uncertain: uncertain.collect(),
        result,
        result_read: low,
        result_high,
        result_high_read: high,
        jumps: tables(&function.body),
        unreached: Vec::new(),
    }
}
