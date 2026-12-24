use dqmj1_link::place::Pool;
use dqmj1_link::witness::{Candidate, STUB_BYTES, Stub, Stubs, Witness, counting_stub};
use dqmj1_map::image::Module;
use dqmj1_map::json::Value;

use crate::hybrid::{HYBRID, address, apply, word};
use crate::relocate::{PARTIAL, module};
use crate::rom::{NOTHING, OVERLAY, POP, PUSH, RETURN, call, jump};
use crate::sample::Sample;
use crate::support::{TestResult, bytes, refuses};
use crate::world::{DATA, FAR_CALL, TABLE, TAIL, VALUE, World, rom, value_of};

const FREE: u32 = 0x01FF_8004;
const FROM: u32 = 0x0200_1000;

struct Told {
    name: String,
    placed: u32,
    entry: u32,
    written: bool,
    counter: Option<u32>,
}

fn told(world: &World) -> TestResult<Vec<Told>> {
    let (_, mut memory) = world.load()?;
    let description = apply(world, &mut memory)?;
    assert_eq!(memory, world.load_from("out.nds")?.1);
    let functions = description.get("functions").and_then(Value::as_list);
    let told = functions.ok_or("none")?.iter().map(|function| {
        let name = function
            .get("name")
            .and_then(Value::as_text)
            .ok_or("no name")?;
        let counter = function
            .get("counter")
            .filter(|counter| **counter != Value::Null);
        Ok(Told {
            name: name.to_owned(),
            placed: address(function.get("placed"))?,
            entry: address(function.get("entry"))?,
            written: function.get("written") == Some(&Value::Bool(true)),
            counter: counter.map(|counter| address(Some(counter))).transpose()?,
        })
    });
    told.collect()
}

fn two_functions(test: &str) -> TestResult<World> {
    let world = World::new(test)?;
    let both = value_of().function("tail", &[NOTHING, RETURN], &[]);
    world.object("battle/value", &both.build())?;
    Ok(world)
}

#[test]
fn a_stub_counts_beside_its_jump() {
    for target in [FROM + 0x400, FROM + 0x401] {
        let stub = Stub {
            address: FROM,
            target,
        };
        let code = counting_stub(stub);
        assert_eq!(code.len(), STUB_BYTES as usize);
        assert_eq!(stub.counter(), FROM + 32);
        assert_eq!(
            code[4..8],
            bytes(&[0xE28F_0000 | (stub.counter() - FROM - 12)])
        );
        assert_eq!(code[32..], [0; 4]);
        let expected = if target & 1 == 0 {
            [jump(FROM + 24, target), 0]
        } else {
            [0xE51F_F004, target]
        };
        assert_eq!(code[24..32], bytes(&expected));
    }
}

#[test]
fn the_functions_that_do_not_fit_are_told() -> TestResult {
    let candidate = |rank: u32, written, refused: Option<&str>| Candidate {
        place: (Module::Overlay1, OVERLAY + rank * 4),
        name: format!("f{rank}"),
        pointer: OVERLAY,
        written,
        refused: refused.map(str::to_owned),
    };
    let all = [
        candidate(0, true, None),
        candidate(1, false, None),
        candidate(2, true, Some("is Thumb")),
        candidate(3, true, None),
        candidate(4, true, None),
    ];
    let choose = |witness: &Witness, room: u32| {
        let mut fast = Pool::default();
        fast.add(FREE, FREE + room);
        Stubs::choose(witness, &all, &mut fast)
    };
    let named = |name: &str| Witness::Named([name.to_owned()].into());
    let found = choose(&Witness::Written, STUB_BYTES * 2)?;
    let ranks: Vec<u32> = found
        .placed
        .keys()
        .map(|place| (place.1 - OVERLAY) / 4)
        .collect();
    assert_eq!((ranks, found.uncounted), (vec![0, 3], 2));
    assert_eq!(choose(&Witness::Nothing, 1_000)?, Stubs::default());
    assert_eq!(choose(&named("f1"), STUB_BYTES)?.placed.len(), 1);
    refuses(choose(&named("f1"), STUB_BYTES - 4), "f1: no room left")?;
    refuses(
        choose(&named("f2"), 1_000),
        "f2 can not be counted, it is Thumb",
    )?;
    refuses(
        choose(&named("f9"), 1_000),
        "f9 is not placed by this build",
    )
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn a_witness_sees_the_calls_between_compiled_functions() -> TestResult {
    let world = two_functions("between")?;
    let report = world.run(&[&HYBRID[..], &["--witness"]].concat())?;
    assert!(report.contains("counted=2\nuncounted=0\n"), "{report}");
    let (_, built) = world.load_from("out.nds")?;
    let functions = told(&world)?;
    let value = &functions[0];
    assert_eq!((value.name.as_str(), value.written), ("value_of", true));
    assert_eq!((value.entry, value.counter), (VALUE, Some(FREE + 32)));
    let hook = word(&built, Module::Overlay1, VALUE);
    assert_eq!(hook, Some(jump(VALUE, FREE)));
    let back = word(&built, Module::Arm9Itcm, FREE + 24);
    assert_eq!(back, Some(jump(FREE + 24, value.placed)));
    let inner = word(&built, Module::Overlay1, value.placed + 4);
    assert_eq!(inner, Some(call(value.placed + 4, TAIL)));
    world.run(&[&HYBRID[..], &["--witness=value_of"]].concat())?;
    let functions = told(&world)?;
    assert_eq!(functions[1].counter, None);
    let (_, built) = world.load_from("out.nds")?;
    let inner = word(&built, Module::Overlay1, functions[0].placed + 4);
    assert_eq!(
        inner,
        Some(call(functions[0].placed + 4, functions[1].placed))
    );
    Ok(())
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn every_function_that_moves_is_named() -> TestResult {
    let world = two_functions("every-name")?;
    module(&world, &PARTIAL)?;
    let functions = told(&world)?;
    let found: Vec<_> = functions
        .iter()
        .map(|one| (one.name.as_str(), one.written, one.placed))
        .collect();
    let expected = [
        ("first", false, OVERLAY + 20),
        ("value_of", true, OVERLAY),
        ("overlay1_02100040", false, OVERLAY + 36),
        ("tail", true, OVERLAY + 12),
    ];
    assert_eq!(found, expected);
    let direct = |one: &Told| one.counter.is_none() && one.entry == one.placed;
    assert!(functions.iter().all(direct));
    Ok(())
}

#[test]
#[ignore = "runs arm-none-eabi-as and arm-none-eabi-ld"]
fn a_moved_module_reaches_its_counters() -> TestResult {
    let world = two_functions("counted-module")?;
    let listed = "first\noverlay1_02100040\ntail\n";
    let list = world.scratch.put("names.txt", listed)?;
    let option = format!("--witness=@{}", list.display());
    let report = module(&world, &[&PARTIAL[..], &[&option]].concat())?;
    assert!(report.contains("counted=3\nuncounted=0\n"), "{report}");
    let functions = told(&world)?;
    let stubs: Vec<_> = functions
        .iter()
        .map(|one| one.counter.map(|at| at - 32))
        .collect();
    let (first, namer, tail) = (FREE, FREE + 36, FREE + 72);
    assert_eq!(stubs, [Some(first), None, Some(namer), Some(tail)]);
    let placed: Vec<u32> = functions.iter().map(|one| one.placed).collect();
    let compact = [20, 0, 36, 12].map(|offset| OVERLAY + offset);
    assert_eq!(placed, compact);
    let entries: Vec<u32> = functions.iter().map(|one| one.entry).collect();
    assert_eq!(entries, [first, OVERLAY, namer, tail]);
    let (_, built) = world.load_from("out.nds")?;
    let ours = |at| word(&built, Module::Overlay1, at);
    assert_eq!(ours(OVERLAY + 4), Some(call(OVERLAY + 4, tail)));
    assert_eq!(ours(OVERLAY + 28), Some(call(OVERLAY + 28, tail)));
    assert_eq!((ours(DATA), ours(DATA + 4)), (Some(namer), Some(first)));
    assert_eq!(word(&built, Module::Arm9, TABLE), Some(namer));
    assert_eq!(
        word(&built, Module::Arm9, FAR_CALL),
        Some(call(FAR_CALL, tail))
    );
    let back = word(&built, Module::Arm9Itcm, first + 24);
    assert_eq!(back, Some(jump(first + 24, OVERLAY + 20)));
    assert_eq!(ours(OVERLAY + 20), Some(PUSH));
    refuse_bad_lists(&world)
}

#[test]
fn a_function_with_unclear_users_is_not_counted() -> TestResult {
    let mut unclear = rom();
    unclear.arm9[0x203] = call(FAR_CALL, OVERLAY);
    unclear.overlays[0] = vec![PUSH, POP, 0, OVERLAY];
    let world = World::of("unclear-count", &unclear)?;
    let first = Sample::default().function("first", &[RETURN], &[]);
    world.object("battle/value", &first.build())?;
    world.run(&["data", "game.nds", "tree", "--map", "map"])?;
    let words = ["module", "game.nds", "tree", "out.nds", "--map", "map"];
    let words = [&words[..], &PARTIAL, &["--witness=first"]].concat();
    refuses(
        world.run(&words),
        "first can not be counted, it is called by an unclear",
    )
}

fn refuse_bad_lists(world: &World) -> TestResult {
    for (text, expected) in [("", "names nothing"), ("tail\ntail\n", "names.txt:2: ")] {
        let list = world.scratch.put("names.txt", text)?;
        let option = format!("--witness=@{}", list.display());
        refuses(world.run(&[&HYBRID[..], &[&option]].concat()), expected)?;
    }
    Ok(())
}
