use std::collections::{BTreeMap, BTreeSet};

use dqmj1_map::decode::{Flow, Mode, decode};
use dqmj1_map::image::{Image, Module};
use dqmj1_map::trace::Defect;

use crate::chart::{Chart, Place};
use crate::memory::Memory;
use crate::reading::{Reading, read_functions};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Aim {
    At(Place),
    Fixed(u32),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Branch,
    Pointer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Site {
    pub module: Module,
    pub address: u32,
    pub owner: Option<u32>,
    pub kind: Kind,
    pub aim: Aim,
}

#[derive(Debug, Default)]
pub struct Survey {
    pub sites: Vec<Site>,
    pub pinned: BTreeMap<Place, String>,
    pub unreached: Vec<(Place, Vec<Place>)>,
    pub doubtful: Vec<(Place, String)>,
}

struct Collector<'a> {
    chart: &'a Chart,
    linked: &'a BTreeSet<Module>,
    written: &'a BTreeMap<Place, &'a str>,
    found: Survey,
}

pub fn survey(
    memory: &Memory,
    chart: &Chart,
    linked: &BTreeSet<Module>,
    written: &BTreeMap<Place, &str>,
) -> Survey {
    let mut collector = Collector {
        chart,
        linked,
        written,
        found: Survey::default(),
    };
    read_functions(memory, chart, memory.modules(), |reading| {
        collector.visit(reading);
    });
    for image in memory.modules().filter_map(|module| memory.image(module)) {
        collector.visit_data(&image);
    }
    for address in memory.entries() {
        for holder in chart.holding(Module::Arm9, *address) {
            collector.pin(holder, "is named by the header of the ROM");
        }
    }
    collector.found
}

impl Collector<'_> {
    fn visit(&mut self, reading: &Reading<'_>) {
        let place = reading.place();
        if self.linked.contains(&place.0) {
            self.visit_shape(reading);
        }
        self.visit_unreached(reading);
        for (&site, step) in &reading.body.steps {
            let (target, mode) = match step.instruction.flow {
                Flow::Call { target, mode } => (target, mode),
                Flow::Jump { target } => (target, reading.body.mode),
                _ => continue,
            };
            if !reading.function.holds(target) {
                self.branch(reading, site, target, mode);
            }
        }
        for (&site, &width) in &reading.body.literals {
            if width == 4
                && reading.function.holds(site)
                && let Some(value) = reading.image.word(site)
            {
                self.pointer(reading, site, value);
            }
        }
        for address in reading.used(self.chart) {
            for holder in self.chart.holding(place.0, address) {
                if holder != place {
                    self.hold(holder, place, address, "is read as data");
                }
            }
        }
    }

    fn visit_shape(&mut self, reading: &Reading<'_>) {
        let place = reading.place();
        if reading.function.mode == Mode::Thumb {
            self.pin(place, "is Thumb");
        }
        for defect in &reading.body.defects {
            self.pin(place, &defect.to_string());
            if let Defect::FallsThrough(next) = defect {
                self.pin((place.0, *next), "is entered without a branch");
            }
        }
        for (_, address) in reading.relative() {
            if !reading.function.holds(address) {
                self.pin(place, "reads what is beside it");
            }
        }
    }

    fn visit_unreached(&mut self, reading: &Reading<'_>) {
        let (module, start) = reading.place();
        let is_arm = reading.function.mode == Mode::Arm;
        for (site, value) in reading.image.words(start, reading.function.end()) {
            let mut covering = reading.body.steps.range(site.saturating_sub(2)..site + 4);
            let runs = covering.any(|(at, step)| at + step.instruction.size > site);
            if runs || reading.body.literals.contains_key(&site) {
                continue;
            }
            let branch = self.branch_to_start(module, site, value).filter(|_| is_arm);
            let branch = branch.filter(|(target, _)| !reading.function.holds(*target));
            self.name_unreached(module, site, branch, value);
            match branch {
                Some((target, mode)) => self.branch(reading, site, target, mode),
                None => self.pointer(reading, site, value),
            }
        }
    }

    fn name_unreached(
        &mut self,
        module: Module,
        site: u32,
        branch: Option<(u32, Mode)>,
        value: u32,
    ) -> Vec<Place> {
        let pointer = branch.map_or(value, |(target, mode)| {
            target | u32::from(mode == Mode::Thumb)
        });
        let aims: Vec<Place> = self.chart.starting_at(module, pointer).collect();
        let concerned = aims.iter().any(|aim| self.linked.contains(&aim.0));
        if concerned || self.linked.contains(&module) {
            self.found.unreached.push(((module, site), aims.clone()));
        }
        aims
    }

    fn branch_to_start(&self, module: Module, site: u32, value: u32) -> Option<(u32, Mode)> {
        let (target, mode) = match decode(Mode::Arm, &value.to_le_bytes(), site).flow {
            Flow::Call { target, mode } => (target, mode),
            Flow::Jump { target } => (target, Mode::Arm),
            _ => return None,
        };
        let pointer = target | u32::from(mode == Mode::Thumb);
        let known = self.chart.starting_at(module, pointer).next();
        known.map(|_| (target, mode))
    }

    fn branch(&mut self, reading: &Reading<'_>, site: u32, target: u32, mode: Mode) {
        let from = reading.place();
        let pointer = target | u32::from(mode == Mode::Thumb);
        let candidates: Vec<Place> = self.chart.starting_at(from.0, pointer).collect();
        let is_arm = reading.function.mode == Mode::Arm;
        let mut aim = Aim::Fixed(pointer);
        match candidates.as_slice() {
            [only] if is_arm => {
                if self.linked.contains(&only.0) {
                    aim = Aim::At(*only);
                }
            }
            [] => {
                for holder in self.chart.holding(from.0, target) {
                    self.hold(holder, from, target, "is entered in the middle");
                }
            }
            several => {
                let reason = "is called by an unclear or Thumb branch";
                for candidate in several {
                    self.hold(*candidate, from, target, reason);
                }
            }
        }
        if is_arm && (self.linked.contains(&from.0) || aim != Aim::Fixed(pointer)) {
            self.add(from, site, Kind::Branch, aim);
        }
    }

    fn pointer(&mut self, reading: &Reading<'_>, site: u32, value: u32) {
        let from = reading.place();
        if self.point(from.0, Some(from.1), site, value) {
            return;
        }
        if reading.function.holds(value) {
            self.pin(from, "holds an address inside itself");
            return;
        }
        for holder in self.chart.holding(from.0, value) {
            if self.written.contains_key(&holder) {
                self.doubt(from.0, site, value, holder);
            } else {
                self.hold(holder, from, value, "is named in the middle");
            }
        }
    }

    fn point(&mut self, module: Module, owner: Option<u32>, site: u32, value: u32) -> bool {
        let candidates: Vec<Place> = self.chart.starting_at(module, value).collect();
        match candidates.as_slice() {
            [] => return false,
            [only] => {
                if self.linked.contains(&only.0) {
                    let (address, kind, aim) = (site, Kind::Pointer, Aim::At(*only));
                    self.found.sites.push(Site {
                        module,
                        address,
                        owner,
                        kind,
                        aim,
                    });
                }
            }
            several => {
                for candidate in several {
                    self.pin(*candidate, "is named by an unclear pointer");
                }
            }
        }
        true
    }

    fn visit_data(&mut self, image: &Image<'_>) {
        for span in self.chart.data(image.module) {
            for (site, value) in image.words(span.address, span.end()) {
                if self.point(image.module, None, site, value) {
                    continue;
                }
                let branch = self.branch_to_start(image.module, site, value);
                if branch.is_some() {
                    for aim in self.name_unreached(image.module, site, branch, value) {
                        self.pin(aim, "is the target of a word outside every function");
                    }
                }
                let holders: Vec<Place> = self.chart.holding(image.module, value).collect();
                for holder in holders
                    .iter()
                    .filter(|holder| !self.written.contains_key(holder))
                {
                    self.doubt(image.module, site, value, *holder);
                }
            }
        }
    }

    fn doubt(&mut self, from: Module, site: u32, value: u32, holder: Place) {
        if self.linked.contains(&holder.0) {
            let (module, start) = holder;
            let text =
                format!("{from} {site:#010x} holds {value:#010x} inside {module} {start:#010x}");
            self.found.doubtful.push((holder, text));
        }
    }

    fn hold(&mut self, holder: Place, user: Place, address: u32, reason: &str) {
        let explained = self.chart.explains(user.0, holder.0, address);
        if self.written.contains_key(&holder) && explained && holder.1 != address {
            self.doubt(user.0, user.1, address, holder);
        } else {
            self.pin(holder, reason);
        }
    }

    fn pin(&mut self, place: Place, reason: &str) {
        if self.linked.contains(&place.0) && self.chart.function(place).is_some() {
            let pinned = self.found.pinned.entry(place);
            pinned.or_insert_with(|| reason.to_owned());
        }
    }

    fn add(&mut self, from: Place, address: u32, kind: Kind, aim: Aim) {
        self.found.sites.push(Site {
            module: from.0,
            address,
            owner: Some(from.1),
            kind,
            aim,
        });
    }
}
