use std::ops::Range;

use super::Place;
use crate::decode::Mode;
use crate::image::Module;
use crate::survey::Territory;

const SECURE_AREA: Range<u32> = 0x0200_0000..0x0200_0800;

#[derive(Debug, Clone, Copy)]
pub struct Atlas<'a> {
    pub territories: &'a [Territory<'a>],
}

impl<'a> Atlas<'a> {
    pub fn over(&self, from: Module, address: u32) -> impl Iterator<Item = &'a Territory<'a>> {
        self.territories.iter().filter(move |territory| {
            from.sees(territory.image.module) && territory.image.covers(address)
        })
    }

    pub fn call(&self, from: Module, address: u32, mode: Mode) -> Option<Place> {
        let mut starts = self
            .over(from, address)
            .filter(|territory| territory.starts_at(address, mode));
        match (starts.next(), starts.next()) {
            (Some(only), None) => Some(place(only, address)),
            (None, None) => self.inside(from, address),
            _ => Some(unknown(address)),
        }
    }

    fn inside(&self, from: Module, address: u32) -> Option<Place> {
        let mut over = self.over(from, address);
        let only = over.next()?;
        if over.next().is_some() {
            return Some(unknown(address));
        }
        let function = only.function_over(address)?;
        let runs = function.body.runs(address);
        runs.then(|| place(only, function.body.entry))
    }

    pub fn holder(&self, from: Module, address: u32) -> Option<&'a Territory<'a>> {
        let mut over = self.over(from, address);
        let only = over.next()?;
        let filler = only.image.module == Module::Arm9 && SECURE_AREA.contains(&address);
        (over.next().is_none() && !filler).then_some(only)
    }

    pub fn data(&self, from: Module, address: u32) -> Option<Place> {
        let Some(only) = self.holder(from, address) else {
            let shared = self.over(from, address).count() > 1;
            return shared.then(|| unknown(address));
        };
        let start = address & !1;
        if only.functions.contains_key(&start) {
            return Some(place(only, start));
        }
        let in_code = only.function_over(address).is_some();
        (!in_code).then(|| place(only, address))
    }
}

fn place(territory: &Territory<'_>, address: u32) -> Place {
    let module = territory.image.module;
    Place {
        module: module.is_in_contract().then_some(module),
        address,
    }
}

const fn unknown(address: u32) -> Place {
    Place {
        module: None,
        address,
    }
}
