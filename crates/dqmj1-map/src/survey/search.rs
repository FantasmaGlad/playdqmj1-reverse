use std::collections::{BTreeMap, BTreeSet};

use super::epilogue::unreachable_epilogue;
use super::needs::refine;
use super::plausible::Judge;
use super::{Evidence, Function, Gap, Seed, Territory, gaps};
use crate::decode::Mode;
use crate::image::{Image, Module};
use crate::trace::{Needs, references, trace, trace_with};

const THUMB_PADDING: [[u8; 2]; 3] = [[0x00, 0x00], [0x00, 0x1C], [0xC0, 0x46]];
const MAX_LOOK_AHEAD: usize = 16;

pub fn survey<'a>(images: Vec<Image<'a>>, seeds: &[Seed]) -> Vec<Territory<'a>> {
    let territories = images.into_iter().map(|image| Territory {
        image,
        functions: BTreeMap::new(),
        interior: BTreeSet::new(),
        epilogues: BTreeMap::new(),
    });
    let mut search = Search {
        territories: territories.collect(),
    };
    search.spread(seeds.to_vec());
    loop {
        let mut found = search.pointed();
        if found.is_empty() {
            found = search.sequential();
        }
        if found.is_empty() && !search.extend() {
            refine(&mut search.territories);
            return search.territories;
        }
        search.spread(found);
    }
}

type Planted = BTreeMap<u32, (Mode, Evidence, u32)>;

impl Territory<'_> {
    fn replant(&mut self, mut planted: Planted) -> Vec<u32> {
        let split: Vec<_> = planted
            .keys()
            .filter_map(|&address| {
                let (&before, function) = self.functions.range(..address).next_back()?;
                let cut = function.body.limit > address;
                let known = (function.body.mode, function.evidence, function.origin);
                cut.then_some((before, known))
            })
            .collect();
        planted.extend(split);
        let traced: Vec<_> = planted
            .iter()
            .map(|(&address, &(mode, evidence, origin))| {
                let new = planted.range(address + 1..).next();
                let known = self.next_start(address);
                let limit = new.map_or(known, |(&start, _)| start.min(known));
                let epilogues = self.epilogues.get(&address);
                let epilogues = epilogues.into_iter().flatten().copied();
                let epilogues: Vec<u32> = epilogues.filter(|start| *start < limit).collect();
                let body = trace_with(&self.image, address, mode, limit, &epilogues);
                let references = references(&self.image, &body, &Needs::unknown());
                let function = Function {
                    evidence,
                    origin,
                    body,
                    references,
                };
                (address, function)
            })
            .collect();
        self.functions.extend(traced);
        planted.into_keys().collect()
    }
}

impl Territory<'_> {
    fn absorb(&mut self) -> Vec<u32> {
        let weak = |(address, function): (&u32, &Function)| {
            let (_, before) = self.functions.range(..address).next_back()?;
            let crossed =
                before.body.mode == function.body.mode && before.body.falls_into(*address);
            (crossed && !function.evidence.is_firm()).then_some(*address)
        };
        let absorbed: Vec<u32> = self.functions.iter().filter_map(weak).collect();
        let mut reopened = Planted::new();
        for address in &absorbed {
            self.functions.remove(address);
            self.interior.insert(*address);
        }
        for address in absorbed {
            if let Some((&before, function)) = self.functions.range(..address).next_back() {
                let known = (function.body.mode, function.evidence, function.origin);
                reopened.insert(before, known);
            }
        }
        self.replant(reopened)
    }
}

struct Search<'a> {
    territories: Vec<Territory<'a>>,
}

impl Search<'_> {
    fn extend(&mut self) -> bool {
        let mut extended = false;
        for territory in &mut self.territories {
            let mut reopened = Planted::new();
            for gap in gaps(territory).into_iter().filter(|gap| !gap.inside) {
                let Some(entry) = unreachable_epilogue(territory, gap.start) else {
                    continue;
                };
                let Some(function) = territory.functions.get(&entry) else {
                    continue;
                };
                let known = (function.body.mode, function.evidence, function.origin);
                let inside = gap.start < function.body.limit;
                let epilogues = territory.epilogues.entry(entry).or_default();
                if inside && epilogues.insert(gap.start) {
                    reopened.insert(entry, known);
                }
            }
            extended |= !reopened.is_empty();
            territory.replant(reopened);
        }
        extended
    }

    fn spread(&mut self, mut seeds: Vec<Seed>) {
        while !seeds.is_empty() {
            let touched = self.plant(&seeds);
            seeds = touched
                .into_iter()
                .chain(self.absorb())
                .flat_map(|(module, address)| self.called(module, address))
                .collect();
        }
    }

    fn plant(&mut self, seeds: &[Seed]) -> Vec<(Module, u32)> {
        let mut touched = Vec::new();
        for territory in &mut self.territories {
            let module = territory.image.module;
            let mut planted = Planted::new();
            for seed in seeds.iter().filter(|seed| seed.module == module) {
                let firm = seed.evidence.is_firm();
                if let Some(known) = territory.functions.get_mut(&seed.address) {
                    if firm && !known.evidence.is_firm() {
                        known.evidence = seed.evidence;
                        known.origin = seed.origin;
                    }
                    continue;
                }
                let inside = !firm && territory.interior.contains(&seed.address);
                if territory.image.holds(seed.address) && !inside {
                    planted
                        .entry(seed.address)
                        .or_insert((seed.mode, seed.evidence, seed.origin));
                }
            }
            if !planted.is_empty() {
                let addresses = territory.replant(planted).into_iter();
                touched.extend(addresses.map(|address| (module, address)));
            }
        }
        touched
    }

    fn absorb(&mut self) -> Vec<(Module, u32)> {
        let mut touched = Vec::new();
        for territory in &mut self.territories {
            let module = territory.image.module;
            let addresses = territory.absorb().into_iter();
            touched.extend(addresses.map(|address| (module, address)));
        }
        touched
    }

    fn called(&self, module: Module, address: u32) -> Vec<Seed> {
        let territory = self
            .territories
            .iter()
            .find(|territory| territory.image.module == module);
        let Some(function) = territory.and_then(|found| found.functions.get(&address)) else {
            return Vec::new();
        };
        let found = &function.references;
        let calls = found.calls.iter().map(|call| (call, Evidence::Call));
        let jumps = found.jumps.iter().map(|jump| (jump, Evidence::Jump));
        let targets = calls
            .chain(jumps)
            .filter_map(|((reference, mode), evidence)| {
                Some(Seed {
                    module: self.holder(module, reference.address)?,
                    address: reference.address,
                    mode: *mode,
                    evidence,
                    origin: reference.site,
                })
            });
        targets.collect()
    }

    fn holder(&self, from: Module, address: u32) -> Option<Module> {
        let mut holders = self
            .territories
            .iter()
            .map(|territory| &territory.image)
            .filter(|image| from.sees(image.module) && image.covers(address));
        let holder = holders.next()?;
        let alone = holders.next().is_none() && holder.holds(address);
        alone.then_some(holder.module)
    }

    fn pointed(&self) -> Vec<Seed> {
        let mut pointers = BTreeMap::new();
        for source in &self.territories {
            for (site, value) in stray_words(source) {
                let (address, mode) = Mode::of_pointer(value);
                if let Some(module) = self.holder(source.image.module, address) {
                    pointers.entry((module, address)).or_insert((mode, site));
                }
            }
        }
        let mut seeds = Vec::new();
        for territory in &self.territories {
            let module = territory.image.module;
            for gap in gaps(territory) {
                let end = if gap.end == territory.image.end() {
                    gap.start.next_multiple_of(4) + 1
                } else {
                    gap.end
                };
                let candidates = pointers.range((module, gap.start)..(module, end));
                seeds.extend(candidates.filter_map(|(&(_, address), &(mode, origin))| {
                    self.propose(territory, gap, address, mode, Evidence::Pointer, origin)
                }));
            }
        }
        seeds
    }

    fn sequential(&self) -> Vec<Seed> {
        let mut seeds = Vec::new();
        for territory in &self.territories {
            let end = territory.image.end();
            for gap in gaps(territory) {
                if gap.inside {
                    seeds.extend(self.hidden(territory, gap));
                    continue;
                }
                if gap.end == end && !leads_to_code(territory, gap.start) {
                    continue;
                }
                let next = [Mode::Arm, Mode::Thumb].into_iter().find_map(|mode| {
                    let address = after_padding(territory, gap.start, mode);
                    self.propose(territory, gap, address, mode, Evidence::Sequence, address)
                });
                seeds.extend(next.or_else(|| {
                    let address = first_prologue(territory, gap)?;
                    self.propose(
                        territory,
                        gap,
                        address,
                        Mode::Arm,
                        Evidence::Sequence,
                        address,
                    )
                }));
            }
        }
        seeds
    }

    fn hidden(&self, territory: &Territory<'_>, gap: Gap) -> Option<Seed> {
        let owner = territory.function_over(gap.start)?;
        let (address, mode) = (gap.start, owner.body.mode);
        let first = territory.image.instruction(mode, address);
        if first.conditional || !first.stacks_link() || territory.interior.contains(&address) {
            return None;
        }
        let body = trace(&territory.image, address, mode, owner.body.limit);
        let judge = Judge {
            territories: &self.territories,
        };
        let accepted = judge.accepts(territory, &body, owner.body.limit);
        accepted.then_some(Seed {
            module: territory.image.module,
            address,
            mode,
            evidence: Evidence::Sequence,
            origin: address,
        })
    }

    fn propose(
        &self,
        territory: &Territory<'_>,
        gap: Gap,
        address: u32,
        mode: Mode,
        evidence: Evidence,
        origin: u32,
    ) -> Option<Seed> {
        let limit = if gap.inside {
            territory.image.end()
        } else {
            gap.end
        };
        let body = trace(&territory.image, address, mode, limit);
        let judge = Judge {
            territories: &self.territories,
        };
        let known = unreachable_epilogue(territory, address).is_some()
            || territory.functions.contains_key(&address)
            || territory.interior.contains(&address);
        let accepted = address < gap.end && !known && judge.accepts(territory, &body, gap.end);
        accepted.then_some(Seed {
            module: territory.image.module,
            address,
            mode,
            evidence,
            origin,
        })
    }
}

fn after_padding(territory: &Territory<'_>, start: u32, mode: Mode) -> u32 {
    let padding = territory.image.range(start, start.next_multiple_of(4));
    let blank = THUMB_PADDING.iter().any(|half| half == padding);
    if mode == Mode::Arm || blank {
        start.next_multiple_of(4)
    } else {
        start
    }
}

fn first_prologue(territory: &Territory<'_>, gap: Gap) -> Option<u32> {
    let mut words = territory.image.words(gap.start, gap.end);
    words.find_map(|(address, _)| {
        let instruction = territory.image.instruction(Mode::Arm, address);
        let opens = !instruction.conditional && instruction.stacks_link();
        opens.then_some(address)
    })
}

fn leads_to_code(territory: &Territory<'_>, start: u32) -> bool {
    let mut address = start;
    for _ in 0..MAX_LOOK_AHEAD {
        let first = territory.image.instruction(Mode::Arm, address);
        if !first.conditional && first.stacks_link() {
            return true;
        }
        let body = trace(&territory.image, address, Mode::Arm, territory.image.end());
        if !body.defects.is_empty() || body.end() == address {
            return false;
        }
        address = body.end();
    }
    false
}

fn stray_words(territory: &Territory<'_>) -> Vec<(u32, u32)> {
    let image = &territory.image;
    let mut words = Vec::new();
    for function in territory.functions.values() {
        let literals = function.body.literals.iter();
        words.extend(literals.filter_map(|(&address, _)| Some((address, image.word(address)?))));
    }
    for gap in gaps(territory) {
        words.extend(image.words(gap.start, gap.end));
    }
    words
}
