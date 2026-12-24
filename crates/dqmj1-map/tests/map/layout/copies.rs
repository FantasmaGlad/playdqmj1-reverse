use dqmj1_map::flow::{Base, Reach};
use dqmj1_map::image::Module;

use super::object::{Field, Fields, UNSIGNED, Unit, field};
use super::{FIRST, SECOND, Tree, at, counts, from, stepped, things};
use crate::check::place;
use crate::support::TestResult;

fn halves(unit: &mut Unit) -> Vec<Field> {
    let half = unit.scalar(2, UNSIGNED);
    let word = unit.scalar(4, UNSIGNED);
    vec![
        field("one", half, 0),
        field("two", half, 2),
        field("three", word, 4),
    ]
}

fn crossed(unit: &mut Unit) -> Vec<Field> {
    let mut fields = halves(unit);
    fields[2].offset = 2;
    fields.remove(1);
    fields
}

fn late(unit: &mut Unit) -> Vec<Field> {
    let word = unit.scalar(4, UNSIGNED);
    let mut fields = halves(unit);
    fields.extend([field("four", word, 10), field("five", word, 14)]);
    fields
}

fn load(base: Base, offset: i32, width: u32, step: u32) -> Reach {
    stepped(from(SECOND, base, offset, width), &[step])
}

fn store(offset: i32, width: u32, step: u32) -> Reach {
    Reach {
        writes: true,
        signed: None,
        ..load(Base::Unknown, offset, width, step)
    }
}

#[test]
fn a_loop_that_copies_whole_structures_may_take_several_fields_at_once() -> TestResult {
    let array = at(0, 4).base;
    let both = vec![load(array, 0, 4, 8), load(array, 4, 4, 8)];
    let cases: [(Fields, Vec<Reach>, usize); 7] = [
        (halves, vec![store(0, 4, 8), store(4, 4, 8)], 0),
        (crossed, vec![store(0, 4, 8), store(4, 4, 8)], 2),
        (halves, Vec::new(), 1),
        (halves, vec![store(0, 8, 8)], 0),
        (halves, vec![store(0, 4, 8)], 1),
        (halves, vec![store(0, 4, 16), store(4, 4, 16)], 1),
        (halves, vec![store(0, 2, 8), store(2, 2, 8)], 1),
    ];
    for (fields, stores, refused) in cases {
        let untyped = stores.len();
        let reaches = [both.clone(), stores].concat();
        let report = Tree::new(vec![things(fields, 8)], reaches).compare("copy-array")??;
        assert_eq!(counts(&report), [2 - refused, 0, 0, untyped, refused]);
    }
    Ok(())
}

#[test]
fn a_structure_copied_in_several_turns_has_an_edge_at_each() -> TestResult {
    let result = Base::Result(Some(place(Module::Arm9, FIRST)));
    let cases: [(Fields, u8, bool, usize); 3] = [
        (halves, 16, true, 0),
        (halves, 16, false, 1),
        (late, 24, true, 1),
    ];
    for (fields, size, copied, refused) in cases {
        let mut reaches = vec![load(result, 0, 8, 8)];
        reaches.extend(copied.then(|| store(0, 8, 8)));
        let report = Tree::new(vec![things(fields, size)], reaches).compare("copy-turns")??;
        assert_eq!(report.refused.len(), refused, "{size} {report:?}");
    }
    Ok(())
}
