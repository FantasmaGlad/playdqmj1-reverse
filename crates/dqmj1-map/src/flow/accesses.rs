use std::collections::BTreeSet;

use super::form::{Root, Word};
use super::solve::{Key, Node, Nodes};
use super::touch::Touch;
use crate::facts::Place;
use crate::image::Module;
use crate::survey::Territory;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Base {
    Fixed(Place),
    Argument(Word),
    Loaded(Place),
    Result(Option<Place>),
    Unknown,
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct Reach {
    pub site: u32,
    pub base: Base,
    pub steps: Vec<u32>,
    pub offset: i32,
    pub width: u32,
    pub signed: Option<bool>,
    pub writes: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FunctionAccesses {
    pub address: u32,
    pub accesses: Vec<Reach>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ModuleAccesses {
    pub module: Module,
    pub functions: Vec<FunctionAccesses>,
}

pub fn accesses(territories: &[Territory<'_>], key: Key, nodes: &Nodes) -> FunctionAccesses {
    let node = nodes.get(&key);
    let reaches = node.map(|node| {
        let reaches = node.local.touches.iter();
        let reaches = reaches.map(|touch| reach(territories, key.0, node, touch));
        reaches.collect::<BTreeSet<Reach>>()
    });
    FunctionAccesses {
        address: key.1,
        accesses: reaches.into_iter().flatten().collect(),
    }
}

fn reach(territories: &[Territory<'_>], from: Module, node: &Node, touch: &Touch) -> Reach {
    let form = touch.form;
    let base = match form.root {
        Root::Fixed(address) => Base::Fixed(place(territories, from, address)),
        Root::Loaded(address) => Base::Loaded(place(territories, from, address)),
        Root::Argument { word, .. } => Base::Argument(word),
        Root::Outcome { of, .. } if !of.high => Base::Result(callee(node, of.site)),
        _ => Base::Unknown,
    };
    let known = base != Base::Unknown;
    Reach {
        site: touch.site,
        base,
        steps: form
            .steps
            .iter()
            .filter(|step| known || *step != 1)
            .collect(),
        offset: form.offset,
        width: touch.width,
        signed: touch.signed,
        writes: touch.writes,
    }
}

fn place(territories: &[Territory<'_>], from: Module, address: u32) -> Place {
    let mut over = territories
        .iter()
        .filter(|territory| from.sees(territory.image.module) && territory.image.covers(address));
    let module = match (over.next(), over.next()) {
        (Some(only), None) => Some(only.image.module),
        _ => None,
    };
    Place { module, address }
}

fn callee(node: &Node, site: u32) -> Option<Place> {
    let mut passages = node.local.passages.iter().zip(&node.targets);
    let (_, targets) = passages.find(|(passage, _)| passage.site == site && !passage.ends)?;
    match targets.as_slice() {
        [] => None,
        [(module, address)] => Some(Place {
            module: Some(*module),
            address: *address,
        }),
        [(_, address), ..] => Some(Place {
            module: None,
            address: *address,
        }),
    }
}
