use dqmj1_map::decode::{Effect, Mode, PROGRAM, bit};
use dqmj1_map::image::{Image, Module};
use dqmj1_map::trace::{Body, Needs, Reference, References, references, trace};

use crate::chart::{Chart, Function, Place};
use crate::memory::Memory;

#[derive(Debug)]
pub struct Reading<'a> {
    pub image: &'a Image<'a>,
    pub function: &'a Function,
    pub body: Body,
    pub references: References,
}

pub fn read_functions(
    memory: &Memory,
    chart: &Chart,
    modules: impl Iterator<Item = Module>,
    mut visit: impl FnMut(&Reading<'_>),
) {
    for image in modules.filter_map(|module| memory.image(module)) {
        for function in chart.functions(image.module) {
            let body = trace(&image, function.start(), function.mode, function.end());
            let references = references(&image, &body, &Needs::unknown());
            visit(&Reading {
                image: &image,
                function,
                body,
                references,
            });
        }
    }
}

impl Reading<'_> {
    pub fn place(&self) -> Place {
        (self.image.module, self.function.start())
    }

    pub fn used(&self, chart: &Chart) -> impl Iterator<Item = u32> {
        let named = self.references.pointers.iter().filter(|reference| {
            let mut known = chart.starting_at(self.image.module, reference.address);
            known.next().is_none()
        });
        self.loaded()
            .chain(named.map(|reference| reference.address))
    }

    pub fn loaded(&self) -> impl Iterator<Item = u32> {
        let found = &self.references;
        let used = found.reads.iter().chain(&found.writes);
        used.map(|reference: &Reference| reference.address)
            .chain(self.body.literals.keys().copied())
            .chain(self.relative().map(|(_, address)| address))
    }

    pub fn relative(&self) -> impl Iterator<Item = (u32, u32)> {
        self.body.steps.iter().filter_map(|(&site, step)| {
            let near = step.instruction.reads & bit(PROGRAM) != 0;
            match step.instruction.effect {
                Effect::Constant { value, .. } if near => Some((site, value)),
                _ => None,
            }
        })
    }

    pub fn entered(&self, chart: &Chart) -> impl Iterator<Item = u32> {
        let found = &self.references;
        let targets = found.calls.iter().chain(&found.jumps);
        targets.filter_map(|(reference, mode)| {
            let pointer = reference.address | u32::from(*mode == Mode::Thumb);
            let mut known = chart.starting_at(self.image.module, pointer);
            known.next().is_none().then_some(reference.address)
        })
    }
}
