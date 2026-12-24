use super::object::{SIGNED, UNSIGNED, Unit, field};
use super::{Tree, at, counts, stepped, thing_fields, things};
use crate::check::expect;
use crate::support::{TestResult, refusal};

const COMPRESSED: u32 = 0x800;
const RELOCATIONS_WITH_ADDENDS: u32 = 4;

#[test]
fn a_broken_object_or_list_of_symbols_is_refused() -> TestResult {
    let whole = things(thing_fields, 10);
    for length in (0..whole.len()).step_by(7) {
        let tree = Tree::new(vec![whole[..length].to_vec()], vec![at(8, 2)]);
        assert!(tree.compare("layout-cut")?.is_err(), "{length}");
    }
    let cases = [
        ("things 0x02000010 \n", "line 1: the address is not"),
        ("things 0x2000010\n", "line 1: the address is not"),
        ("things\n", "line 1: no address"),
        ("a b 0x02000010\n", "line 1: the address is not"),
        ("t-h 0x02000010\n", "line 1: the name is not a word"),
        (
            "b 0x02000010\na 0x02000000\n",
            "line 2: the addresses are not sorted",
        ),
        (
            "a 0x02000000\na 0x02000010\n",
            "line 2: the name is given twice",
        ),
        ("", "holds no symbol"),
    ];
    for (symbols, reason) in cases {
        let mut tree = Tree::of(vec![at(8, 2)]);
        symbols.clone_into(&mut tree.symbols);
        expect(refusal(tree.compare("layout-symbols")?), reason);
    }
    Ok(())
}

#[test]
fn a_changed_byte_never_breaks_the_reader() -> TestResult {
    let whole = things(thing_fields, 10);
    for index in 0..whole.len() {
        let mut changed = whole.clone();
        changed[index] ^= 0xFF;
        let tree = Tree::new(vec![changed], vec![at(8, 2)]);
        drop(tree.compare("layout-changed")?);
    }
    Ok(())
}

#[test]
fn an_object_whose_types_cannot_be_read_as_they_are_is_refused() -> TestResult {
    let unit = || {
        let mut unit = Unit::new();
        let half = unit.scalar(2, UNSIGNED);
        unit.variable("things", half);
        unit
    };
    let cases = [
        (
            unit().build_with(1, COMPRESSED, 1),
            "compressed debug information",
        ),
        (
            unit().build_with(RELOCATIONS_WITH_ADDENDS, 0, 1),
            "keeps the values of its debug information outside",
        ),
    ];
    for (object, reason) in cases {
        let tree = Tree::new(vec![object], vec![at(0, 2)]);
        expect(refusal(tree.compare("layout-kind")?), reason);
    }
    let read = Tree::new(vec![unit().build()], vec![at(0, 2)]);
    assert!(read.compare("layout-kind")??.is_accepted());
    Ok(())
}

#[test]
fn a_name_has_one_type_in_every_object() -> TestResult {
    let same_size = |unit: &mut Unit| {
        let mut fields = thing_fields(unit);
        fields[0].name = "number";
        fields
    };
    let fewer = |unit: &mut Unit| {
        let mut fields = thing_fields(unit);
        fields.pop();
        fields
    };
    let good = || things(thing_fields, 10);
    for (other, accepted) in [
        (good(), true),
        (things(same_size, 10), false),
        (things(fewer, 10), false),
        (things(thing_fields, 12), false),
    ] {
        let found = Tree::new(vec![good(), other], vec![at(8, 2)]).compare("layout-twice")?;
        assert_eq!(found.is_ok(), accepted);
        if !accepted {
            expect(refusal(found), "has two types in the objects");
        }
    }
    Ok(())
}

#[test]
fn a_local_name_gives_no_type_and_a_private_one_only_when_alone() -> TestResult {
    let mut unit = Unit::new();
    let int = unit.scalar(4, SIGNED);
    unit.written("choose", int, ("things", int));
    unit.hidden_variable("things", int);
    let hidden = unit.build();
    let good = things(thing_fields, 10);
    let mut declared = Unit::new();
    let thing = declared.scalar(4, SIGNED);
    declared.function("other", thing, &[]);
    for (width, expected) in [(4, [1, 0, 0, 0, 0]), (2, [0, 0, 0, 0, 1])] {
        let private = Tree::new(vec![hidden.clone()], vec![at(0, width)]);
        assert_eq!(counts(&private.compare("layout-private")??), expected);
    }
    let mut unit = Unit::new();
    let int = unit.scalar(4, SIGNED);
    unit.written("other", int, ("things", int));
    let local = unit.build();
    let alone = Tree::new(vec![local.clone()], vec![at(0, 4)]);
    assert_eq!(counts(&alone.compare("layout-local")??), [0, 0, 0, 1, 0]);
    let both = Tree::new(vec![local, declared.build(), good], vec![at(8, 2)]);
    assert!(both.compare("layout-local")??.is_accepted());
    Ok(())
}

#[test]
fn a_function_that_is_written_names_the_fields_that_it_reaches() -> TestResult {
    let writers: [fn(&mut Unit, u32); 3] = [
        |unit, int| unit.written("other", int, ("local", int)),
        |unit, int| {
            let declared = unit.function("other", int, &[]);
            unit.body_of(declared);
        },
        |unit, int| {
            unit.function("other", int, &[]);
        },
    ];
    for (write, refused) in writers.into_iter().zip([1, 1, 0]) {
        let mut unit = Unit::new();
        let int = unit.scalar(4, SIGNED);
        write(&mut unit, int);
        let objects = vec![unit.build(), things(thing_fields, 10)];
        let skipped = stepped(at(5, 1), &[2]);
        let tree = Tree::new(objects, vec![at(8, 2), at(5, 1), at(5, 2), skipped]);
        let report = tree.compare("layout-written")??;
        assert_eq!(
            counts(&report),
            [1, 3 - refused, 0, 0, refused],
            "{report:?}"
        );
    }
    let mut unit = Unit::new();
    let half = unit.scalar(2, UNSIGNED);
    unit.written("other", half, ("local", half));
    let named = things(
        |unit| {
            let half = unit.scalar(2, UNSIGNED);
            vec![field("unknown_0", half, 0), field("last", half, 8)]
        },
        10,
    );
    let tree = Tree::new(vec![unit.build(), named], vec![at(0, 2), at(8, 2)]);
    assert_eq!(counts(&tree.compare("layout-exact")??), [1, 1, 0, 0, 0]);
    Ok(())
}
