use std::collections::BTreeSet;
use std::fs;

use dqmj1_link::relocate::unwritten;
use dqmj1_map::files::notes_path;
use dqmj1_map::image::Module;

use crate::relocate::module;
use crate::rom::{NOTHING, RETURN};
use crate::sample::Sample;
use crate::support::{TestResult, refuses};
use crate::world::{FIRST, NAMER, TAIL, VALUE, World, notes};

fn without_origin(test: &str) -> TestResult<World> {
    let world = World::new(test)?;
    let known = notes(Module::Overlay1, &[FIRST, VALUE, TAIL]);
    fs::write(
        notes_path(&world.scratch.join("map"), Module::Overlay1),
        known,
    )?;
    let all = ["first", "value_of", "tail"].iter();
    let all = all.fold(Sample::default(), |sample, name| {
        sample.function(name, &[NOTHING, RETURN], &[])
    });
    world.object("battle/value", &all.build())?;
    Ok(world)
}

#[test]
fn a_function_without_origin_keeps_a_module_from_being_whole() -> TestResult {
    let world = without_origin("origin")?;
    let (_, memory) = world.load()?;
    let modules = BTreeSet::from([Module::Overlay1]);
    let written = world.objects()?;
    let found = unwritten(&world.chart(&memory)?, &modules, &written.written());
    assert_eq!(found, (vec![], vec![(Module::Overlay1, NAMER)]));
    let refused = module(&world, &["--module", "overlay1"]);
    let refused = refused.map_err(|err| std::io::Error::other(err.to_string()));
    refuses(
        refused,
        "0 of the game, 1 of unsettled origin, see --partial",
    )
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn a_function_without_origin_is_counted_and_named() -> TestResult {
    let world = without_origin("origin-named")?;
    let report = module(&world, &["--module", "overlay1", "--partial"])?;
    assert!(report.starts_with("status=PARTIAL\n"), "{report}");
    assert!(report.contains("remaining=0\nunsettled=1\n"), "{report}");
    let named = "unsettled_functions=overlay1/0x02100040\n";
    assert!(report.contains(named), "{report}");
    Ok(())
}
