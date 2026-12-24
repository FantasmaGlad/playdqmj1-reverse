use std::collections::BTreeMap;

use dqmj1_map::decode::Mode;
use dqmj1_map::image::Module;

use super::{Request, Survey};
use crate::LinkError;
use crate::chart::{Chart, Function, Place};
use crate::hybrid::{blank, fast_pool};
use crate::memory::Memory;
use crate::object::{Object, Objects};
use crate::place::{Placed, Pool};

const FUNCTION_ALIGNMENT: u32 = 4;

#[derive(Debug, Default)]
pub struct Layout {
    pub pieces: Vec<Placed>,
    pub places: BTreeMap<Place, u32>,
    pub freed: Vec<(Module, u32, u32)>,
    pub overflow: u32,
    pub fast: Pool,
    pub fast_constants: Vec<String>,
}

impl Layout {
    pub fn new(
        memory: &Memory,
        chart: &Chart,
        objects: &Objects,
        survey: &Survey,
        request: &Request<'_>,
    ) -> Result<Self, LinkError> {
        let written = objects.written();
        let mut layout = Self::default();
        let mut pools = BTreeMap::new();
        for &module in request.modules {
            let moves = |function: &&Function| {
                let place = (module, function.start());
                let ours = function.is_game || written.contains_key(&place);
                ours && function.mode == Mode::Arm && !survey.pinned.contains_key(&place)
            };
            let moving: Vec<&Function> = chart.functions(module).filter(moves).collect();
            let runs = layout.free(module, &moving);
            pools.insert(module, pool(module, runs, request.by)?);
        }
        let mut room = Room {
            pools,
            fast: fast_pool(memory)?,
            overflow: 0,
        };
        for (index, object) in objects.all().iter().enumerate() {
            layout.place_object(index, object, chart, survey, &mut room)?;
        }
        let freed = layout.freed.clone();
        for (module, start, end) in freed {
            for function in chart.functions(module) {
                let place = (module, function.start());
                let inside = (start..end).contains(&place.1);
                if inside && !written.contains_key(&place) && !survey.pinned.contains_key(&place) {
                    let (size, name) = (function.span.size, format!("{module} {:#010x}", place.1));
                    let (_, address) = room.take(module, size, FUNCTION_ALIGNMENT, &name)?;
                    layout.places.insert(place, address);
                }
            }
        }
        layout.overflow = room.overflow;
        layout.fast = room.fast;
        Ok(layout)
    }

    pub fn clear(&self, memory: &mut Memory) -> Result<(), LinkError> {
        for (module, start, end) in &self.freed {
            blank(memory, *module, *start, *end)?;
        }
        Ok(())
    }

    fn free(&mut self, module: Module, moving: &[&Function]) -> Vec<(u32, u32)> {
        let mut runs: Vec<(u32, u32)> = Vec::new();
        for function in moving {
            match runs.last_mut() {
                Some(last) if last.1 == function.start() => last.1 = function.end(),
                _ => runs.push((function.start(), function.end())),
            }
        }
        self.freed
            .extend(runs.iter().map(|(start, end)| (module, *start, *end)));
        runs
    }

    fn place_object(
        &mut self,
        index: usize,
        object: &Object,
        chart: &Chart,
        survey: &Survey,
        room: &mut Room,
    ) -> Result<(), LinkError> {
        for (section, piece) in object.pieces() {
            let mut exports = object
                .exports
                .iter()
                .filter(|export| export.section == section);
            let pinned = exports.find_map(|export| {
                let place = export
                    .place
                    .filter(|place| survey.pinned.contains_key(place))?;
                Some((place, export))
            });
            let name = format!("{}.o {}", object.path, piece.name);
            let (module, address) = if let Some((place, export)) = pinned {
                let function = chart.function(place).filter(|function| {
                    piece.size <= function.span.size
                        && place.1.is_multiple_of(piece.align)
                        && export.value == u32::from(function.mode == Mode::Thumb)
                });
                let function = function.ok_or_else(|| misfit(&name, place, survey))?;
                self.freed.push((place.0, place.1, function.end()));
                place
            } else {
                let taken = room.take(object.module, piece.size, piece.align, &name)?;
                if taken.0 != object.module {
                    self.fast_constants.extend(object.constants(piece));
                }
                taken
            };
            self.pieces.push(Placed {
                object: index,
                section,
                module,
                address,
            });
        }
        Ok(())
    }
}

fn misfit(name: &str, place: Place, survey: &Survey) -> LinkError {
    let (module, start) = place;
    let reason = survey.pinned.get(&place).map_or("", String::as_str);
    LinkError::refused(format!(
        "{name}: {module} {start:#010x} {reason}, and it does not fit there"
    ))
}

fn pool(module: Module, runs: Vec<(u32, u32)>, by: u32) -> Result<Pool, LinkError> {
    let longest = runs
        .iter()
        .map(|(start, end)| end - start)
        .max()
        .unwrap_or(0);
    if longest <= by {
        let reason = format!("{module} has no run of functions longer than {by} bytes to move");
        return Err(LinkError::refused(reason));
    }
    let mut pool = Pool::default();
    let mut left = by;
    for (start, end) in runs {
        let blank = if end - start == longest {
            std::mem::take(&mut left)
        } else {
            0
        };
        pool.add(start + blank, end);
    }
    Ok(pool)
}

struct Room {
    pools: BTreeMap<Module, Pool>,
    fast: Pool,
    overflow: u32,
}

impl Room {
    fn take(
        &mut self,
        home: Module,
        size: u32,
        align: u32,
        name: &str,
    ) -> Result<(Module, u32), LinkError> {
        let own = self.pools.get_mut(&home);
        if let Some(address) = own.and_then(|pool| pool.first(size, align)) {
            return Ok((home, address));
        }
        self.overflow += size;
        let full = || LinkError::refused(format!("{name}: no room for its {size} bytes"));
        Ok((
            Module::Arm9Itcm,
            self.fast.first(size, align).ok_or_else(full)?,
        ))
    }
}
