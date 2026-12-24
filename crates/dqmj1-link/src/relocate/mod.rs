mod layout;
mod survey;

use std::collections::{BTreeMap, BTreeSet};

use dqmj1_map::decode::Mode;
use dqmj1_map::image::Module;

use crate::LinkError;
use crate::branch::retarget;
use crate::chart::{Chart, Function, Place};
use crate::error::Refusals;
use crate::hybrid::{Installed, absolutes, pointers, require_private_bodies, write_pieces};
use crate::linker::{aim_elsewhere, link};
use crate::memory::Memory;
use crate::object::Objects;
use crate::output::Workshop;
use crate::symbols::Symbols;
use crate::witness::{Candidate, Stubs, Witness};
pub use layout::Layout;
pub use survey::{Aim, Kind, Site, Survey, survey};

#[derive(Debug)]
pub struct Request<'a> {
    pub modules: &'a BTreeSet<Module>,
    pub by: u32,
    pub partial: bool,
    pub witness: &'a Witness,
}

#[derive(Debug, Default)]
pub struct Outcome {
    pub installed: Vec<Installed>,
    pub common: Vec<String>,
    pub remaining: usize,
    pub unsettled: Vec<Place>,
    pub moved: usize,
    pub branches: usize,
    pub pointers: usize,
    pub overflow: u32,
    pub fast_constants: Vec<String>,
    pub uncounted: usize,
    pub pinned: Vec<String>,
    pub unreached: Vec<Place>,
    pub doubtful: Vec<String>,
}

pub fn build(
    memory: &mut Memory,
    chart: &Chart,
    symbols: &Symbols,
    objects: &Objects,
    workshop: &Workshop,
    request: &Request<'_>,
) -> Result<Outcome, LinkError> {
    let written = objects.written();
    let (remaining, unsettled) = unwritten(chart, request.modules, &written);
    require_whole(request, remaining.len(), unsettled.len())?;
    let doubtful = require_private_bodies(memory, chart, &written)?;
    let survey = survey(memory, chart, request.modules, &written);
    let mut layout = Layout::new(memory, chart, objects, &survey, request)?;
    require_no_symbol_inside(chart, symbols, &layout)?;
    let (candidates, common) = candidates(symbols, objects, &survey, &layout);
    let stubs = Stubs::choose(request.witness, &candidates, &mut layout.fast)?;
    let places = entries(&candidates, &stubs);
    let moved = |place| places.get(&place).copied();
    let absolutes = absolutes(symbols, objects.all(), moved);
    let mut pieces = link(workshop, objects.all(), &layout.pieces, &absolutes)?;
    let mut outcome = Outcome {
        remaining: remaining.len(),
        unsettled,
        doubtful,
        overflow: layout.overflow,
        fast_constants: std::mem::take(&mut layout.fast_constants),
        uncounted: stubs.uncounted,
        common,
        pinned: described(chart, &written, &survey.pinned),
        ..Outcome::default()
    };
    count_compiled(objects, &layout, &mut pieces, &candidates, &stubs)?;
    let original = memory.clone();
    layout.clear(memory)?;
    write_pieces(memory, &layout.pieces, &pieces)?;
    let bodies = Bodies {
        chart,
        original: &original,
        moved: &layout.places,
        places: &places,
        written: &written,
    };
    bodies.copy(memory)?;
    stubs.write(memory)?;
    outcome.aim(memory, &survey.sites, &bodies)?;
    outcome.name_doubts(survey, &bodies);
    outcome.install(candidates, &stubs);
    Ok(outcome)
}

impl Outcome {
    fn install(&mut self, candidates: Vec<Candidate>, stubs: &Stubs) {
        for candidate in candidates {
            let stub = stubs.placed.get(&candidate.place);
            let placed = Mode::of_pointer(candidate.pointer).0;
            if candidate.written || placed != candidate.place.1 || stub.is_some() {
                self.installed.push(Installed {
                    place: candidate.place,
                    name: candidate.name,
                    placed,
                    entry: stub.map_or(candidate.pointer, |stub| stub.address),
                    written: candidate.written,
                    counter: stub.map(|stub| stub.counter()),
                });
            }
        }
    }

    fn aim(
        &mut self,
        memory: &mut Memory,
        sites: &[Site],
        bodies: &Bodies<'_>,
    ) -> Result<(), LinkError> {
        for site in sites {
            let changed = usize::from(bodies.aim(memory, site)?);
            match site.kind {
                Kind::Branch => self.branches += changed,
                Kind::Pointer => self.pointers += changed,
            }
        }
        Ok(())
    }

    fn name_doubts(&mut self, survey: Survey, bodies: &Bodies<'_>) {
        let doubtful = survey.doubtful.into_iter();
        let concerned = doubtful.filter(|(holder, _)| bodies.places.contains_key(holder));
        self.doubtful.extend(concerned.map(|(_, text)| text));
        let unreached = survey.unreached.into_iter();
        let concerned = unreached.filter(|((module, site), aims)| {
            let holder = bodies.chart.over(*module, *site);
            let inside = holder.map(|holder| (*module, holder.start()));
            inside.is_some_and(|holder| bodies.moved.contains_key(&holder))
                || aims.iter().any(|aim| bodies.places.contains_key(aim))
        });
        self.unreached.extend(concerned.map(|(site, _)| site));
        let moved = bodies.moved.iter();
        self.moved = moved.filter(|(place, to)| place.1 != **to).count();
    }
}

fn candidates(
    symbols: &Symbols,
    objects: &Objects,
    survey: &Survey,
    layout: &Layout,
) -> (Vec<Candidate>, Vec<String>) {
    let mut common = Vec::new();
    let mut found = Vec::new();
    for (place, name, pointer) in pointers(objects.all(), &layout.pieces) {
        match place {
            Some(place) => found.push((place, name, pointer, true)),
            None => common.push(name),
        }
    }
    let moved = layout.places.iter();
    found.extend(moved.map(|(place, pointer)| (*place, symbols.name_of(*place), *pointer, false)));
    found.sort();
    let candidates = found
        .into_iter()
        .map(|(place, name, pointer, written)| Candidate {
            place,
            name,
            pointer,
            written,
            refused: survey.pinned.get(&place).cloned(),
        });
    (candidates.collect(), common)
}

fn count_compiled(
    objects: &Objects,
    layout: &Layout,
    pieces: &mut [Vec<u8>],
    candidates: &[Candidate],
    stubs: &Stubs,
) -> Result<(), LinkError> {
    let counted = candidates.iter().filter(|one| one.written);
    let aims = counted.filter_map(|one| {
        let stub = stubs.placed.get(&one.place)?;
        Some((one.name.as_str(), stub.address))
    });
    aim_elsewhere(objects.all(), &layout.pieces, pieces, &aims.collect())
}

fn entries(candidates: &[Candidate], stubs: &Stubs) -> BTreeMap<Place, u32> {
    let entries = candidates.iter().map(|one| {
        let stub = stubs.placed.get(&one.place);
        (one.place, stub.map_or(one.pointer, |stub| stub.address))
    });
    entries.collect()
}

pub fn unwritten(
    chart: &Chart,
    modules: &BTreeSet<Module>,
    written: &BTreeMap<Place, &str>,
) -> (Vec<Place>, Vec<Place>) {
    let functions = modules.iter().flat_map(|module| {
        let functions = chart.functions(*module);
        functions.map(move |function| ((*module, function.start()), function))
    });
    let (mut game, mut unsettled) = (Vec::new(), Vec::new());
    for (place, function) in functions {
        if written.contains_key(&place) {
            continue;
        }
        if function.is_game {
            game.push(place);
        } else if !function.is_settled {
            unsettled.push(place);
        }
    }
    (game, unsettled)
}

fn require_whole(
    request: &Request<'_>,
    remaining: usize,
    unsettled: usize,
) -> Result<(), LinkError> {
    if request.partial || remaining + unsettled == 0 {
        return Ok(());
    }
    Err(LinkError::refused(format!(
        "functions without a source: {remaining} of the game, \
         {unsettled} of unsettled origin, see --partial"
    )))
}

fn described(
    chart: &Chart,
    written: &BTreeMap<Place, &str>,
    pinned: &BTreeMap<Place, String>,
) -> Vec<String> {
    let kept = pinned.iter().filter(|(place, _)| {
        let is_game = chart
            .function(**place)
            .is_some_and(|function| function.is_game);
        is_game || written.contains_key(place)
    });
    kept.map(|((module, address), reason)| format!("{module} {address:#010x} {reason}"))
        .collect()
}

fn require_no_symbol_inside(
    chart: &Chart,
    symbols: &Symbols,
    layout: &Layout,
) -> Result<(), LinkError> {
    let mut refusals = Refusals::default();
    for place in layout.places.keys() {
        let end = chart.function(*place).map_or(place.1, Function::end);
        for address in symbols.inside(place.0, place.1 + 1, end) {
            let (module, start) = place;
            refusals.add(format!(
                "{address:#010x} is a symbol inside {module} {start:#010x}"
            ));
        }
    }
    refusals.into_result()
}

struct Bodies<'a> {
    chart: &'a Chart,
    original: &'a Memory,
    moved: &'a BTreeMap<Place, u32>,
    places: &'a BTreeMap<Place, u32>,
    written: &'a BTreeMap<Place, &'a str>,
}

impl Bodies<'_> {
    fn copy(&self, memory: &mut Memory) -> Result<(), LinkError> {
        for (place, address) in self.moved {
            let Some(function) = self.chart.function(*place) else {
                continue;
            };
            let image = self.original.image(place.0);
            let bytes = image.map(|image| image.range(function.start(), function.end()).to_vec());
            let bytes = bytes.unwrap_or_default();
            let module = self.module_of(place.0, *address);
            if module != place.0 {
                memory.extend(module, address.saturating_add(function.span.size));
            }
            memory.write(module, *address, &bytes)?;
        }
        Ok(())
    }

    fn module_of(&self, home: Module, address: u32) -> Module {
        if self.chart.covers(home, address) {
            home
        } else {
            Module::Arm9Itcm
        }
    }

    fn aim(&self, memory: &mut Memory, site: &Site) -> Result<bool, LinkError> {
        let owner = site.owner.map(|start| (site.module, start));
        if owner.is_some_and(|owner| self.written.contains_key(&owner)) {
            return Ok(false);
        }
        let start = owner.and_then(|owner| Some((owner.1, *self.moved.get(&owner)?)));
        let address = start.map_or(site.address, |(old, new)| site.address - old + new);
        let module = self.module_of(site.module, address);
        let pointer = match site.aim {
            Aim::Fixed(pointer) => pointer,
            Aim::At(place) => {
                let known = self.chart.function(place).map(Function::pointer);
                self.places
                    .get(&place)
                    .copied()
                    .or(known)
                    .unwrap_or(place.1)
            }
        };
        let lost = || {
            let from = site.module;
            LinkError::refused(format!(
                "{from} {:#010x} can not reach {pointer:#010x}",
                site.address
            ))
        };
        let image = self.original.image(site.module);
        let old = image
            .and_then(|image| image.word(site.address))
            .ok_or_else(lost)?;
        let new = match site.kind {
            Kind::Pointer => pointer,
            Kind::Branch => retarget(old, address, pointer).ok_or_else(lost)?,
        };
        memory.write(module, address, &new.to_le_bytes())?;
        Ok(old != new)
    }
}
