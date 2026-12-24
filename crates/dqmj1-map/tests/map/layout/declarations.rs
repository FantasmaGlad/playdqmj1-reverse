use dqmj1_map::flow::{Base, Word};
use dqmj1_map::image::Module;

use super::object::{Field, Fields, UNSIGNED, Unit, field};
use super::{FIRST, SECOND, Tree, at, counts, from, thing_fields, things};
use crate::check::{expect, place};
use crate::support::{TestResult, refusal};

const WORD: Base = Base::Argument(Word::Register(0));

fn forward(name: &str) -> Vec<u8> {
    let mut unit = Unit::new();
    let thing = unit.incomplete(name);
    let pointer = unit.pointer(thing);
    unit.function("choose", pointer, &[pointer]);
    unit.build()
}

fn definition(fields: Fields) -> Vec<u8> {
    let mut unit = Unit::new();
    let fields = fields(&mut unit);
    unit.group("thing", 10, &fields);
    unit.build()
}

fn wrong_fields(unit: &mut Unit) -> Vec<Field> {
    let word = unit.scalar(4, UNSIGNED);
    vec![field("wrong", unit.array(word, 2), 0)]
}

fn chosen(objects: Vec<Vec<u8>>) -> Tree {
    let mut tree = Tree::new(objects, Vec::new());
    tree.first = [2, 4].map(|offset| from(FIRST, WORD, offset, 1)).into();
    tree
}

#[test]
fn a_structure_is_judged_by_its_definition_in_any_order() -> TestResult {
    let cases = [
        (things(thing_fields, 10), 1),
        (things(wrong_fields, 10), 2),
        (definition(thing_fields), 1),
        (definition(wrong_fields), 2),
    ];
    for (whole, refused) in cases {
        let ahead = [forward("thing"), whole];
        let [first, second] = ahead.clone();
        for objects in [ahead, [second, first]] {
            let report = chosen(objects.into()).compare("declared-order")??;
            assert_eq!(counts(&report), [2 - refused, 0, 0, 0, refused]);
        }
    }
    Ok(())
}

#[test]
fn two_types_of_what_a_pointer_aims_at_are_refused() -> TestResult {
    let blind = || {
        let mut unit = Unit::new();
        let pointer = unit.untyped_pointer();
        unit.function("choose", pointer, &[pointer]);
        unit.build()
    };
    let plain = |unit: &mut Unit| {
        let mut fields = thing_fields(unit);
        fields[2].bits = None;
        fields[2].offset = 4;
        fields
    };
    let defined = [thing_fields, wrong_fields].map(definition);
    let cases = [
        vec![things(thing_fields, 10), things(plain, 10)],
        vec![things(thing_fields, 10), things(wrong_fields, 10)],
        vec![things(thing_fields, 10), blind()],
        vec![things(thing_fields, 10), forward("other")],
        [vec![forward("thing")], defined.into()].concat(),
    ];
    for mut objects in cases {
        for _ in 0..objects.len() {
            objects.rotate_left(1);
            let mut tree = chosen(objects.clone());
            "choose 0x02000000\n".clone_into(&mut tree.symbols);
            let found = tree.compare("declared-two")?;
            expect(refusal(found), "choose has two types in the objects");
        }
    }
    Ok(())
}

#[test]
fn a_structure_that_aims_at_itself_is_compared_once() -> TestResult {
    let looped = |width: u8| {
        let mut unit = Unit::new();
        let count = unit.scalar(width, UNSIGNED);
        let own = unit.pointer_to_next();
        unit.group(
            "node",
            8,
            &[field("next", own, 0), field("count", count, 4)],
        );
        unit.function("choose", own, &[own]);
        unit.build()
    };
    let same = Tree::new(vec![looped(4), looped(4)], vec![at(0, 4)]);
    assert!(same.compare("declared-loop")?.is_ok());
    let other = Tree::new(vec![looped(4), looped(2)], vec![at(0, 4)]);
    expect(refusal(other.compare("declared-loop")?), "has two types");
    Ok(())
}

#[test]
fn an_array_has_the_size_that_one_object_gives() -> TestResult {
    let array = |count: Option<u8>| {
        let mut unit = Unit::new();
        let half = unit.scalar(2, UNSIGNED);
        let open = unit.open_array(half);
        let shape = count.map_or(open, |count| unit.array(half, count));
        unit.variable("things", shape);
        unit.build()
    };
    let mut unit = Unit::new();
    let half = unit.scalar(2, UNSIGNED);
    let (open, whole) = (unit.open_array(half), unit.array(half, 4));
    let declared = unit.variable("things", open);
    unit.defined_variable(declared, whole);
    for objects in [
        vec![array(None), array(Some(4))],
        vec![array(Some(4)), array(None)],
        vec![unit.build()],
    ] {
        let tree = Tree::new(objects, vec![at(6, 2), at(8, 2)]);
        let report = tree.compare("declared-array")??;
        assert_eq!(counts(&report), [1, 0, 0, 0, 1], "{report:?}");
    }
    let tree = Tree::new(vec![array(Some(4)), array(Some(3))], vec![at(6, 2)]);
    expect(refusal(tree.compare("declared-array")?), "has two types");
    Ok(())
}

#[test]
fn a_private_function_is_judged_unless_a_public_one_has_its_name() -> TestResult {
    let mut unit = Unit::new();
    let fields = wrong_fields(&mut unit);
    let thing = unit.group("thing", 10, &fields);
    let pointer = unit.pointer(thing);
    unit.hidden_function("choose", pointer);
    let hidden = unit.build();
    let result = Base::Result(Some(place(Module::Arm9, FIRST)));
    for (objects, refused) in [
        (vec![hidden.clone()], 1),
        (vec![hidden, things(thing_fields, 10)], 0),
    ] {
        let tree = Tree::new(objects, vec![from(SECOND, result, 8, 2)]);
        let report = tree.compare("declared-private")??;
        assert_eq!(counts(&report), [1 - refused, 0, 0, 0, refused]);
    }
    Ok(())
}
