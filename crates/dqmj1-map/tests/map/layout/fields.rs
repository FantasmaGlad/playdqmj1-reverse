use super::object::{Field, SIGNED, UNSIGNED, Unit, field};
use super::{SECOND, THINGS, Tree, at, counts, reach, signed, stepped, thing_fields, things};
use crate::check::place;
use crate::support::TestResult;
use dqmj1_map::flow::{Base, Reach};
use dqmj1_map::image::Module;
use dqmj1_map::layout::Conversion;

#[test]
fn an_access_fits_the_field_that_it_covers() -> TestResult {
    let fitting = vec![
        at(0, 2),
        at(8, 2),
        at(18, 2),
        signed(at(2, 2)),
        at(4, 1),
        stepped(at(8, 2), &[10]),
        stepped(at(-10, 2), &[10]),
        stepped(at(-20, 2), &[10]),
        stepped(at(10, 20), &[10]),
        at(0, 20),
        at(2, 8),
        Reach {
            base: Base::Fixed(place(Module::Arm9, THINGS - 4)),
            ..at(12, 2)
        },
    ];
    let expected = fitting.len();
    let report = Tree::of(fitting).compare("layout-fits")??;
    assert_eq!(counts(&report), [expected, 0, 0, 0, 0], "{report:?}");
    assert!(report.is_accepted());
    Ok(())
}

#[test]
fn an_access_beside_across_or_beyond_the_fields_is_refused() -> TestResult {
    let cases = [
        (at(0, 1), "thing.count across"),
        (at(1, 1), "thing.count across"),
        (at(2, 4), "thing.gain across"),
        (at(7, 2), "thing.unknown_5 across"),
        (at(4, 2), "thing.low across"),
        (stepped(at(0, 2), &[12]), "thing.count shape"),
        (stepped(at(0, 2), &[4, 10]), "thing.count shape"),
        (at(20, 2), "things outside"),
        (at(-2, 2), "things outside"),
        (at(12, 12), "things outside"),
        (at(4, 8), "thing.low across"),
        (at(2, 2), "thing.gain sign"),
        (at(1, 8), "thing.count across"),
        (stepped(at(0, 8), &[4]), "thing shape"),
        (stepped(at(0, 20), &[4]), "things shape"),
        (at(1, 12), "things across"),
        (stepped(at(5, 2), &[4]), "thing.unknown_5 shape"),
        (stepped(at(28, 2), &[10]), "things outside"),
        (stepped(at(-22, 2), &[10]), "things outside"),
    ];
    for (wrong, reason) in cases {
        let tree = Tree::of(vec![at(8, 2), wrong.clone()]);
        let report = tree.compare("layout-refused")??;
        assert_eq!(report.refused.len(), 1, "{wrong:?} {report:?}");
        let expected = format!("arm9 0x02000008 at 0x02000008: {reason}: the load of ");
        assert!(report.refused[0].starts_with(&expected), "{report:?}");
        assert!(!report.is_accepted());
        assert!(report.to_text().contains("status=REFUSED"));
        assert!(report.to_json().contains("\"accepted\": false"));
    }
    Ok(())
}

#[test]
fn a_step_belongs_to_an_array_that_is_long_enough() -> TestResult {
    let bytes = |size: u8| {
        things(
            move |unit| {
                let byte = unit.scalar(1, UNSIGNED);
                vec![field("bytes", unit.array(byte, size), 0)]
            },
            size,
        )
    };
    for (size, steps, refused, skipping) in [
        (3, &[4][..], 1, 0),
        (4, &[4], 0, 0),
        (4, &[1, 4], 0, 0),
        (3, &[1, 4], 1, 0),
        (4, &[8], 1, 0),
        (6, &[4], 0, 1),
        (7, &[4], 0, 1),
        (7, &[4, 5], 0, 0),
        (6, &[1, 4], 0, 0),
    ] {
        let tree = Tree::new(vec![bytes(size)], vec![at(0, 1), stepped(at(1, 1), steps)]);
        let report = tree.compare("layout-steps")??;
        let found = (report.refused.len(), report.total().skipping);
        assert_eq!(found, (refused, skipping), "{size} {steps:?} {report:?}");
    }
    let alone = Tree::new(vec![bytes(6)], vec![stepped(at(1, 1), &[4])]);
    assert!(alone.compare("layout-steps")??.is_accepted());
    Ok(())
}

#[test]
fn what_the_types_do_not_say_is_counted_and_not_admitted() -> TestResult {
    let doubts = vec![
        at(5, 1),
        stepped(at(5, 2), &[3]),
        stepped(at(0, 2), &[1]),
        stepped(at(8, 2), &[1, 10]),
        Reach {
            site: SECOND,
            ..reach(Base::Unknown)
        },
        at(8, 2),
    ];
    let report = Tree::of(doubts).compare("layout-doubt")??;
    assert_eq!(counts(&report), [1, 2, 2, 1, 0], "{report:?}");
    let report = Tree::of(vec![at(5, 1)]).compare("layout-nothing")??;
    assert!(!report.is_accepted());
    assert!(report.to_text().contains("nothing is proven"));
    Ok(())
}

#[test]
fn a_sign_that_half_of_the_loads_contradict_is_refused() -> TestResult {
    let both = |right: usize, wrong: usize| {
        let sites = |count: usize, reach: Reach| {
            let steps = (0..count).map(move |index| vec![10; usize::from(index > 0)]);
            steps.map(move |steps| stepped(reach.clone(), &steps))
        };
        let right = sites(right, signed(at(2, 2)));
        let mut all: Vec<Reach> = right.chain(sites(wrong, at(2, 2))).collect();
        all.push(at(0, 2));
        Tree::of(all).compare("layout-sign")
    };
    let report = both(2, 1)??;
    let expected = Conversion {
        field: "thing.gain".to_owned(),
        kept: 2,
        contrary: 1,
    };
    assert_eq!(report.conversions, [expected]);
    assert_eq!((report.total().converted, report.refused.len()), (1, 0));
    let text = report.to_text();
    assert!(text.contains("thing.gain is converted: kept=2 contrary=1\n"));
    for (right, wrong) in [(1, 1), (1, 2)] {
        let report = both(right, wrong)??;
        assert_eq!((report.total().converted, report.refused.len()), (0, wrong));
    }
    Ok(())
}

#[test]
fn a_false_field_is_refused() -> TestResult {
    let wide = |unit: &mut Unit| {
        let mut fields = thing_fields(unit);
        fields[0].shape = unit.scalar(4, UNSIGNED);
        fields.remove(1);
        fields
    };
    let unsigned = |unit: &mut Unit| {
        let mut fields = thing_fields(unit);
        fields[1].shape = fields[0].shape;
        fields
    };
    let moved = |unit: &mut Unit| {
        let mut fields = thing_fields(unit);
        fields[4].offset = 7;
        fields
    };
    let objects = [
        things(wide, 10),
        things(unsigned, 10),
        things(moved, 10),
        things(thing_fields, 12),
    ];
    for object in objects {
        let loads = vec![
            at(0, 2),
            signed(at(2, 2)),
            at(4, 1),
            stepped(at(8, 2), &[10]),
        ];
        let report = Tree::new(vec![object], loads).compare("layout-false")??;
        assert!(!report.refused.is_empty(), "{report:?}");
    }
    Ok(())
}

#[test]
fn a_bit_field_and_an_enumeration_have_their_unit_and_their_sign() -> TestResult {
    let object = things(
        |unit| {
            let half = unit.scalar(2, UNSIGNED);
            let byte = unit.scalar(1, SIGNED);
            let bits = |name, offset| Field {
                bits: Some(3),
                ..field(name, half, offset)
            };
            vec![
                bits("low", 0),
                bits("high", 27),
                field("state", unit.enumeration(1, UNSIGNED), 4),
                field("side", unit.enumeration(1, SIGNED), 5),
                field("face", unit.enumeration_of(byte, 1), 6),
            ]
        },
        10,
    );
    let loads = [
        (at(0, 2), 0),
        (at(2, 2), 0),
        (signed(at(2, 2)), 0),
        (at(3, 1), 1),
        (at(4, 1), 0),
        (signed(at(4, 1)), 1),
        (signed(at(5, 1)), 0),
        (at(5, 1), 1),
        (signed(at(6, 1)), 0),
        (at(6, 1), 1),
    ];
    for (load, refused) in loads {
        let tree = Tree::new(vec![object.clone()], vec![load.clone()]);
        let report = tree.compare("layout-units")??;
        assert_eq!(report.refused.len(), refused, "{load:?} {report:?}");
    }
    Ok(())
}
