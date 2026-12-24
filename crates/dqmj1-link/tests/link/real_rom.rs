use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};

use dqmj1_link::actions::run;
use dqmj1_link::cartridge::{Cartridge, EUROPEAN_ROM};
use dqmj1_link::chart::{Chart, Function, Place};
use dqmj1_link::cli::parse;
use dqmj1_link::data::describe;
use dqmj1_link::memory::Memory;
use dqmj1_link::object::Objects;
use dqmj1_link::output::Workshop;
use dqmj1_link::relocate::{self, Kind, Layout, Request, survey};
use dqmj1_link::symbols::{MODULES, Symbols};
use dqmj1_link::witness::Witness;
use dqmj1_map::decode::Flow;
use dqmj1_map::image::Module;
use dqmj1_map::trace::trace;

use crate::support::{Scratch, TestResult};

fn rom() -> TestResult<PathBuf> {
    let path = std::env::var_os("PLAYDQMJ1_ROM_EUR").ok_or("PLAYDQMJ1_ROM_EUR is not set")?;
    Ok(PathBuf::from(path))
}

fn game() -> TestResult<(Memory, Chart)> {
    let (_, memory) = Cartridge::open(&rom()?, EUROPEAN_ROM)?.load()?;
    let map = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../map");
    let chart = Chart::open(&map, &memory)?;
    Ok((memory, chart))
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn the_european_rom_is_built_again() -> TestResult {
    let scratch = Scratch::new("european")?;
    let words = [
        "original".into(),
        rom()?.into(),
        scratch.join("out.nds").into(),
    ];
    let report = run(&parse(words)?, EUROPEAN_ROM)?;
    assert!(
        report.contains(&format!("built={EUROPEAN_ROM}\n")),
        "{report}"
    );
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn everything_that_names_the_battle_is_found() -> TestResult {
    let (memory, chart) = game()?;
    let linked = BTreeSet::from([Module::Overlay1]);
    let found = survey(&memory, &chart, &linked, &BTreeMap::new());
    let count = |module, owned: bool| {
        let sites = found.sites.iter();
        let pointers = sites.filter(|site| site.kind == Kind::Pointer && site.module == module);
        pointers
            .filter(|site| site.owner.is_some() == owned)
            .count()
    };
    assert_eq!(count(Module::Overlay1, false), 1_235);
    assert_eq!(count(Module::Overlay1, true), 113);
    let outside = found
        .sites
        .iter()
        .filter(|site| site.module == Module::Arm9);
    let outside: Vec<u32> = outside.map(|site| site.address).collect();
    assert_eq!(outside, [0x0207_7754, 0x0207_7758, 0x0207_775C]);
    assert_eq!(found.unreached, []);
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn the_data_covers_all_that_is_not_code() -> TestResult {
    let (memory, chart) = game()?;
    let data = describe(&memory, &chart, &Symbols::default());
    let mut expected = 0;
    for module in MODULES {
        let size = memory.region(module).ok_or("no module")?.size();
        let code: u32 = chart
            .functions(module)
            .map(|function| function.span.size)
            .sum();
        expected += u64::from(size - code);
    }
    assert_eq!(data.bytes, expected);
    assert_eq!(data.text.lines().count(), data.lines);
    Ok(())
}

type Uses = (Vec<u32>, Vec<u32>);

fn uses(memory: &Memory, place: Place, function: &Function) -> TestResult<Uses> {
    let image = memory.image(place.0).ok_or("no module")?;
    let end = place.1 + function.span.size;
    let body = trace(&image, place.1, function.mode, end);
    let outside = |target: &u32| !(place.1..end).contains(target);
    let branches = body
        .steps
        .values()
        .filter_map(|step| match step.instruction.flow {
            Flow::Call { target, .. } | Flow::Jump { target } => Some(target),
            _ => None,
        });
    let literals = body.literals.iter().filter(|(_, width)| **width == 4);
    let literals = literals.filter_map(|(address, _)| image.word(*address));
    Ok((branches.filter(outside).collect(), literals.collect()))
}

fn require_same_aims(
    original: &Memory,
    built: &Memory,
    chart: &Chart,
    places: &BTreeMap<Place, u32>,
) -> TestResult<usize> {
    let mut count = 0;
    for module in original.modules() {
        let followed = |value: u32| {
            let known: Vec<Place> = chart.starting_at(module, value).collect();
            match known.as_slice() {
                [only] => places.get(only).copied().unwrap_or(value),
                _ => value,
            }
        };
        for function in chart.functions(module) {
            let from = (module, function.start());
            let address = places.get(&from).copied().unwrap_or(from.1);
            let inside = chart.covers(module, address);
            let to = (if inside { module } else { Module::Arm9Itcm }, address);
            let (branches, literals) = uses(original, from, function)?;
            let branches: Vec<u32> = branches.into_iter().map(followed).collect();
            let literals: Vec<u32> = literals.into_iter().map(followed).collect();
            assert_eq!(
                uses(built, to, function)?,
                (branches, literals),
                "{from:x?}"
            );
            count += 1;
        }
    }
    Ok(count)
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR, runs arm-none-eabi-as and arm-none-eabi-ld"]
fn a_moved_module_aims_where_it_did() -> TestResult {
    let scratch = Scratch::new("aims")?;
    let (original, chart) = game()?;
    let (symbols, objects) = (Symbols::default(), Objects::default());
    for (module, by) in [
        (Module::Overlay1, 4),
        (Module::Overlay0, 252),
        (Module::Arm9, 16),
    ] {
        let modules = BTreeSet::from([module]);
        let request = Request {
            modules: &modules,
            by,
            partial: true,
            witness: &Witness::Nothing,
        };
        let mut built = original.clone();
        let workshop = Workshop::beside(&scratch.join("out"))?;
        relocate::build(&mut built, &chart, &symbols, &objects, &workshop, &request)?;
        let found = survey(&original, &chart, &modules, &objects.written());
        let layout = Layout::new(&original, &chart, &objects, &found, &request)?;
        let moved = layout.places.iter().filter(|(place, to)| place.1 != **to);
        assert!(moved.count() > 400, "{module}");
        assert_eq!(
            require_same_aims(&original, &built, &chart, &layout.places)?,
            9_131
        );
    }
    Ok(())
}

#[test]
#[ignore = "reads the EUR ROM named by PLAYDQMJ1_ROM_EUR"]
fn the_functions_without_origin_are_counted() -> TestResult {
    let (_, chart) = game()?;
    let count = |module| {
        let modules = BTreeSet::from([module]);
        let (game, unsettled) = relocate::unwritten(&chart, &modules, &BTreeMap::new());
        (game.len(), unsettled.len())
    };
    assert_eq!(count(Module::Arm9), (1_087, 452));
    assert_eq!(count(Module::Overlay0), (1_770, 100));
    assert_eq!(count(Module::Overlay1), (1_693, 0));
    assert_eq!(count(Module::Overlay2), (134, 353));
    Ok(())
}
