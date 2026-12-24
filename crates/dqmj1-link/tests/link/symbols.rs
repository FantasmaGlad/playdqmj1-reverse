use std::fs;

use dqmj1_link::symbols::Symbols;
use dqmj1_map::image::Module;

use crate::support::{TestResult, refusal, refuses};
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
    assert_eq!(symbols.name_of((Module::Overlay1, DATA)), "names");
    assert_eq!(
        symbols.name_of((Module::Arm9Itcm, 0x01FF_8000)),
        "arm9_itcm_01ff8000"
    );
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
        ("a 0x02100000\r\n", 1, "the address is not"),
        ("a 0x02100000\nfirst 0x02100010", 2, "the last line is cut"),
        ("b 0x02100000\na 0x02100000\n", 2, "is not sorted"),
        (
            "a 0x02100000\nb 0x02100000\n",
            2,
            "a and b share 0x02100000",
        ),
        (
            "__aeabi_idiv 0x02100000\nb 0x02100000\n",
            2,
            "__aeabi_idiv and b share 0x02100000",
        ),
    ] {
        world.scratch.put(file, text)?;
        let reason = refusal(Symbols::open(&world.tree(), &chart))?;
        assert!(
            reason.contains(&format!("overlay1.sym:{line}: ")),
            "{reason}"
        );
        assert!(reason.contains(expected), "{text:?}: {reason}");
    }
    let long = "a".repeat(128);
    world.scratch.put(file, format!("{long} 0x02100000\n"))?;
    Symbols::open(&world.tree(), &chart)?;
    world.scratch.put(file, format!("{long}a 0x02100000\n"))?;
    refuses(Symbols::open(&world.tree(), &chart), "is not a name")?;
    let shared = "__aeabi_idiv 0x02100000\n__aeabi_idivmod 0x02100000\n";
    world.scratch.put(file, shared)?;
    assert!(
        Symbols::open(&world.tree(), &chart)?
            .get("__aeabi_idivmod")
            .is_some()
    );
    world.scratch.put(file, "first 0x02100000\n")?;
    world
        .scratch
        .put("tree/rom/eur/overlay2.sym", "first 0x02100004\n")?;
    refuses(
        Symbols::open(&world.tree(), &chart),
        "overlay2.sym:1: first has two addresses",
    )?;
    world.scratch.put(file, "")?;
    world.scratch.put("tree/rom/eur/overlay2.sym", "")?;
    let empty = Symbols::open(&world.tree(), &chart)?;
    assert_eq!(empty.get("first"), None);
    let gone = world.scratch.join("tree/rom/eur/arm9-itcm.sym");
    fs::rename(&gone, world.scratch.join("tree/rom/eur/overlay9.sym"))?;
    refuses(
        Symbols::open(&world.tree(), &chart),
        "arm9-itcm.sym: missing",
    )?;
    Ok(())
}
