use std::fs;

use dqmj1_link::symbols::Symbols;
use dqmj1_map::image::Module;

use crate::support::{TestResult, refusal};
use crate::world::{DATA, FIRST, VALUE, World};

#[test]
fn a_symbol_is_a_function_when_the_map_opens_one_there() -> TestResult {
    let world = World::new("symbols")?;
    let (_, memory) = world.load()?;
    let symbols = Symbols::open(&world.tree(), &world.chart(&memory)?)?;
    let value = symbols.get("value_of").ok_or("no function")?;
    assert_eq!(
        (value.place, value.is_function),
        ((Module::Overlay1, VALUE), true)
    );
    let data = symbols.get("names").ok_or("no data")?;
    assert_eq!((data.pointer, data.is_function), (DATA, false));
    assert_eq!(symbols.name_at((Module::Overlay1, DATA)), Some("names"));
    assert_eq!(symbols.inside(Module::Overlay1, FIRST + 1, DATA).count(), 2);
    Ok(())
}

#[test]
fn a_line_that_breaks_the_format_is_named() -> TestResult {
    let world = World::new("lines")?;
    let (_, memory) = world.load()?;
    let chart = world.chart(&memory)?;
    let file = "tree/rom/eur/overlay1.sym";
    for (text, line, expected) in [
        ("first\n", 1, "a name and an address are expected"),
        ("first  0x02100000\n", 1, "the address is not"),
        ("1st 0x02100000\n", 1, "is not a name"),
        ("first 0x2100000\n", 1, "the address is not"),
        ("first 0x0210005C \n", 1, "the address is not"),
        ("first 0x0210005C\n", 1, "the address is not"),
        ("a 0x02100010\nb 0x02100000\n", 2, "is not sorted"),
        ("a 0x02100000\na 0x02100010\n", 2, "a has two addresses"),
        ("a 0x02000800\n", 1, "is outside overlay1"),
        ("a 0x02100000\n\n", 2, "a name and an address are expected"),
    ] {
        world.scratch.put(file, text)?;
        let reason = refusal(Symbols::open(&world.tree(), &chart))?;
        assert!(
            reason.contains(&format!("overlay1.sym:{line}: ")),
            "{reason}"
        );
        assert!(reason.contains(expected), "{text:?}: {reason}");
    }
    world.scratch.put(file, "first 0x02100000")?;
    assert!(refusal(Symbols::open(&world.tree(), &chart))?.contains("the last line is cut"));
    world.scratch.put(file, "first 0x02100000\n")?;
    world
        .scratch
        .put("tree/rom/eur/overlay2.sym", "first 0x02100004\n")?;
    let reason = refusal(Symbols::open(&world.tree(), &chart))?;
    assert!(
        reason.contains("overlay2.sym:1: first has two addresses"),
        "{reason}"
    );
    world.scratch.put(file, "")?;
    world.scratch.put("tree/rom/eur/overlay2.sym", "")?;
    let empty = Symbols::open(&world.tree(), &chart)?;
    assert_eq!(empty.get("first"), None);
    fs::remove_dir_all(world.scratch.join("tree/rom/eur"))?;
    let reason = refusal(Symbols::open(&world.tree(), &chart))?;
    assert!(reason.contains("holds no symbol file"), "{reason}");
    Ok(())
}
