use dqmj1_map::flow::{Base, Reach, Word};
use dqmj1_map::image::Module;

use super::object::{SIGNED, UNSIGNED, Unit, field};
use super::{CHOSEN, FIRST, SECOND, THINGS, Tree, at, counts, from, stepped, thing_fields};
use crate::check::place;
use crate::support::TestResult;

type Pick<T> = fn(&Types) -> T;

const RESULT: Base = Base::Result(Some(place(Module::Arm9, FIRST)));
const LOADED: Base = Base::Loaded(place(Module::Arm9, CHOSEN));

const fn argument(register: u8) -> Base {
    Base::Argument(Word::Register(register))
}

fn through(base: Base, offset: i32, width: u32) -> Reach {
    let own = matches!(base, Base::Argument(_));
    from(if own { FIRST } else { SECOND }, base, offset, width)
}

struct Types {
    int: u32,
    long: u32,
    pointer: u32,
    group: u32,
    blind: u32,
}

fn declared(result: fn(&Types) -> u32, parameters: fn(&Types) -> Vec<u32>) -> Vec<u8> {
    let mut unit = Unit::new();
    let fields = thing_fields(&mut unit);
    let group = unit.group("thing", 10, &fields);
    let types = Types {
        int: unit.scalar(4, SIGNED),
        long: unit.scalar(8, UNSIGNED),
        pointer: unit.pointer(group),
        group,
        blind: unit.untyped_pointer(),
    };
    let things = unit.array(group, 2);
    unit.variable("things", things);
    unit.variable("chosen", result(&types));
    unit.function("choose", result(&types), &parameters(&types));
    unit.build()
}

fn judged(name: &str, object: Vec<u8>, reach: Reach) -> TestResult<([usize; 5], String)> {
    let mut tree = Tree::new(vec![object], vec![at(8, 2)]);
    match reach.site {
        FIRST => tree.first.push(reach),
        _ => tree.second.push(reach),
    }
    let report = tree.compare(name)??;
    let refused = report.refused.first().cloned().unwrap_or_default();
    Ok((counts(&report), refused))
}

#[test]
fn a_pointer_reaches_the_fields_of_what_it_aims_at() -> TestResult {
    for base in [argument(0), RESULT, LOADED] {
        for (offset, width, steps, refusal) in [
            (8, 2, &[][..], ""),
            (18, 2, &[10], ""),
            (8, 1, &[], "thing.last across"),
            (10, 2, &[], "thing outside"),
            (8, 2, &[4], "thing.last shape"),
            (8, 2, &[4, 10], "thing.last shape"),
        ] {
            let object = declared(|types| types.pointer, |types| vec![types.pointer]);
            let reach = stepped(through(base, offset, width), steps);
            let (counts, refused) = judged("pointer-fields", object, reach)?;
            let accepted = usize::from(refusal.is_empty());
            assert_eq!(counts, [1 + accepted, 0, 0, 0, 1 - accepted], "{refused}");
            assert!(refused.contains(refusal), "{refused}");
        }
    }
    Ok(())
}

#[test]
fn what_is_declared_as_no_pointer_is_refused_as_a_base() -> TestResult {
    for (base, refusal) in [
        (argument(0), "choose.r0 shape"),
        (argument(1), "choose.r1 shape"),
        (Base::Argument(Word::Stack(0)), "choose.stack0 shape"),
        (RESULT, "choose.result shape"),
        (LOADED, "*chosen shape"),
    ] {
        let object = || declared(|types| types.int, |types| vec![types.int]);
        let (counts, refused) = judged("pointer-none", object(), through(base, 0, 4))?;
        assert_eq!(counts, [1, 0, 0, 0, 1], "{refused}");
        assert!(refused.contains(refusal), "{refused}");
        let index = stepped(through(base, 0, 4), &[1]);
        assert_eq!(judged("pointer-none", object(), index)?.0, [1, 0, 0, 1, 0]);
        let blind = declared(|types| types.blind, |types| vec![types.blind; 5]);
        assert_eq!(
            judged("pointer-none", blind, through(base, 0, 4))?.0,
            [1, 0, 0, 1, 0]
        );
    }
    let given = declared(|types| types.group, |types| vec![types.pointer]);
    let hidden = judged("pointer-none", given, through(argument(0), 0, 4))?;
    assert_eq!(hidden.0, [1, 0, 0, 1, 0]);
    let doubted = declared(|types| types.int, |_| Vec::new());
    let doubted = judged("pointer-none", doubted, through(argument(3), 0, 4))?;
    assert_eq!(doubted.0, [1, 0, 0, 1, 0]);
    Ok(())
}

#[test]
fn a_parameter_lies_where_the_calls_put_it() -> TestResult {
    let int: Pick<u32> = |types| types.int;
    let group: Pick<u32> = |types| types.group;
    let cases: [(Pick<u32>, Pick<Vec<u32>>, Word); 6] = [
        (
            int,
            |types| vec![types.int, types.pointer],
            Word::Register(1),
        ),
        (group, |types| vec![types.pointer], Word::Register(1)),
        (
            int,
            |types| vec![types.long, types.pointer],
            Word::Register(2),
        ),
        (
            int,
            |types| vec![types.int, types.long, types.pointer],
            Word::Stack(0),
        ),
        (
            int,
            |types| vec![types.group, types.int, types.int, types.pointer],
            Word::Stack(1),
        ),
        (
            int,
            |types| [vec![types.int; 6], vec![types.pointer]].concat(),
            Word::Stack(2),
        ),
    ];
    for (result, parameters, word) in cases {
        for (known, fitting) in [(true, 2), (false, 1)] {
            let words = (0..3).map(Word::Register).chain((0..3).map(Word::Stack));
            for other in words.filter(|other| (*other == word) == known) {
                let object = declared(result, parameters);
                let (counts, refused) = judged(
                    "pointer-parameter",
                    object,
                    through(Base::Argument(other), 8, 2),
                )?;
                assert_eq!(counts[0], fitting, "{word} {other} {refused}");
            }
        }
    }
    Ok(())
}

#[test]
fn a_pointer_to_a_number_may_have_a_constant_index() -> TestResult {
    let mut unit = Unit::new();
    let int = unit.scalar(4, SIGNED);
    let pointer = unit.pointer(int);
    unit.function("choose", int, &[pointer]);
    unit.variable("things", int);
    let object = unit.build();
    for (offset, width, fitting) in [(8, 4, 1), (-4, 4, 1), (6, 2, 0), (4, 16, 1), (2, 16, 0)] {
        let mut tree = Tree::new(vec![object.clone()], Vec::new());
        tree.first = vec![through(argument(0), offset, width)];
        let report = tree.compare("layout-index")??;
        assert_eq!(counts(&report)[0], fitting, "{report:?}");
    }
    Ok(())
}

#[test]
fn a_pointer_is_found_in_an_array_and_in_a_structure() -> TestResult {
    let mut unit = Unit::new();
    let int = unit.scalar(4, SIGNED);
    let bytes = unit.scalar(1, UNSIGNED);
    let bytes = unit.array(bytes, 4);
    let fields = thing_fields(&mut unit);
    let thing = unit.group("thing", 10, &fields);
    let pointer = unit.pointer(thing);
    let fields = [
        field("number", int, 0),
        field("aim", pointer, 4),
        field("unknown_8", bytes, 8),
    ];
    let holder = unit.group("holder", 12, &fields);
    let holders = unit.array(holder, 2);
    unit.variable("things", holders);
    let object = unit.build();
    for (offset, expected) in [
        (4, [1, 0, 0, 0, 0]),
        (16, [1, 0, 0, 0, 0]),
        (12, [0, 0, 0, 0, 1]),
        (8, [0, 0, 0, 1, 0]),
    ] {
        let base = Base::Loaded(place(Module::Arm9, THINGS + offset));
        let tree = Tree::new(vec![object.clone()], vec![through(base, 8, 2)]);
        let report = tree.compare("layout-nested")??;
        assert_eq!(counts(&report), expected, "{offset} {report:?}");
    }
    Ok(())
}

#[test]
fn a_step_may_belong_to_the_array_that_ends_a_structure() -> TestResult {
    let mut unit = Unit::new();
    let int = unit.scalar(4, SIGNED);
    let half = unit.scalar(2, UNSIGNED);
    let fields = [field("start", int, 0), field("name", int, 8)];
    let chunk = unit.group("chunk", 12, &fields);
    let chunks = unit.open_array(chunk);
    let fields = [field("count", half, 8), field("chunks", chunks, 12)];
    let file = unit.group("file", 12, &fields);
    let pointer = unit.pointer(file);
    unit.function("choose", int, &[pointer]);
    let object = unit.build();
    for (offset, width, steps, refusal) in [
        (0x14, 4, &[12][..], ""),
        (0x08, 2, &[12], ""),
        (0x10, 4, &[12], "file outside"),
        (0x14, 4, &[8], "chunk.name shape"),
    ] {
        let mut tree = Tree::new(vec![object.clone()], Vec::new());
        tree.first = vec![stepped(through(argument(0), offset, width), steps)];
        let refused = tree.compare("pointer-open")??.refused.concat();
        assert_eq!(refused.is_empty(), refusal.is_empty(), "{refused}");
        assert!(refused.contains(refusal), "{offset} {refused}");
    }
    Ok(())
}

#[test]
fn a_loop_of_words_never_fits_smaller_numbers() -> TestResult {
    let mut unit = Unit::new();
    let int = unit.scalar(4, SIGNED);
    let half = unit.scalar(2, UNSIGNED);
    let pointer = unit.pointer(half);
    unit.function("choose", int, &[pointer]);
    let mut tree = Tree::new(vec![unit.build()], Vec::new());
    for (step, offset) in [(4, 0), (8, 0), (8, 4)] {
        let load = stepped(through(argument(0), offset, 4), &[step]);
        let store = Reach {
            writes: true,
            ..load.clone()
        };
        tree.first.extend([load, store]);
    }
    let report = tree.compare("pointer-words")??;
    assert_eq!(counts(&report), [0, 0, 0, 0, 6], "{report:?}");
    Ok(())
}

#[test]
fn several_words_end_at_the_edge_of_a_field() -> TestResult {
    for (start, refused) in [(6, 1), (8, 0)] {
        let mut unit = Unit::new();
        let int = unit.scalar(4, SIGNED);
        let half = unit.scalar(2, UNSIGNED);
        let fields = [
            field("one", int, 0),
            field("two", half, 4),
            field("three", int, start),
        ];
        let thing = unit.group("thing", 12, &fields);
        unit.variable("things", thing);
        let report = Tree::new(vec![unit.build()], vec![at(0, 8)]).compare("pointer-end")??;
        assert_eq!(counts(&report), [1 - refused, 0, 0, 0, refused]);
    }
    Ok(())
}
