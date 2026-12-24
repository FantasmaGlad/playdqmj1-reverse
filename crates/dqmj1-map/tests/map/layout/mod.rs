mod object;

use std::collections::BTreeSet;
use std::fs;
use std::process::Command;

use dqmj1_map::MapError;
use dqmj1_map::files::write_reading;
use dqmj1_map::flow::{Answer, Base, Reach, Word};
use dqmj1_map::image::Module;
use dqmj1_map::layout::{Report, compare};

use self::object::{Field, field, fields, object};
use crate::check::{Sample, expect, place};
use crate::flow::{idle, reach};
use crate::support::{Scratch, TestResult, refusal};

const FIRST: u32 = 0x0200_0000;
const SECOND: u32 = FIRST + 8;
const THINGS: u32 = FIRST + 0x10;
const CHOSEN: u32 = FIRST + 0x24;
const SIZE: u8 = 10;
const SYMBOLS: &str = "choose 0x02000000\nthings 0x02000010\nchosen 0x02000024\n";

struct Tree {
    object: Vec<u8>,
    symbols: String,
    justified: Option<&'static str>,
    first: Vec<Reach>,
    second: Vec<Reach>,
}

impl Tree {
    fn new(fields: &[Field], size: u8) -> Self {
        Self {
            object: object(fields, size),
            symbols: SYMBOLS.to_owned(),
            justified: None,
            first: Vec::new(),
            second: Vec::new(),
        }
    }

    fn of(second: Vec<Reach>) -> Self {
        Self {
            second,
            ..Self::new(&fields(), SIZE)
        }
    }

    fn compare(self, name: &str) -> TestResult<Result<Report, MapError>> {
        let (map, root) = self.install(name)?;
        Ok(compare(map.path(), root.path(), &root.join("debug")))
    }

    fn install(mut self, name: &str) -> TestResult<(Scratch, Scratch)> {
        let mut sample = Sample::new();
        sample.first().functions[0].reads = vec![place(Module::Arm9, THINGS)];
        let function = &mut sample.first().functions[1];
        function.calls = vec![place(Module::Arm9, FIRST)];
        function.reads = [THINGS, CHOSEN]
            .map(|address| place(Module::Arm9, address))
            .into();
        function.writes.clone_from(&function.reads);
        let mut reading = idle(&sample.modules);
        reading.flows[0].functions[0].arguments = BTreeSet::from([Word::Register(0)]);
        reading.flows[0].functions[0].result_read = Answer::Yes;
        self.first.sort();
        self.second.sort();
        reading.accesses[0].functions[0].accesses = self.first;
        reading.accesses[0].functions[1].accesses = self.second;
        let scratch = Scratch::new(name)?;
        sample.write(&scratch)?;
        write_reading(scratch.path(), &reading)?;
        let root = Scratch::new(&format!("{name}-tree"))?;
        fs::create_dir_all(root.join("debug/deep"))?;
        fs::create_dir_all(root.join("rom/eur"))?;
        fs::write(root.join("debug/deep/thing.o"), &self.object)?;
        fs::write(root.join("rom/eur/arm9.sym"), &self.symbols)?;
        if let Some(text) = self.justified {
            fs::write(root.join("rom/eur/justified.txt"), text)?;
        }
        Ok((scratch, root))
    }
}

fn at(offset: i32, width: u32) -> Reach {
    Reach {
        site: SECOND,
        offset,
        width,
        signed: (width < 4).then_some(false),
        ..reach(Base::Fixed(place(Module::Arm9, THINGS)))
    }
}

fn stepped(mut reach: Reach, steps: &[u32]) -> Reach {
    reach.steps = steps.to_vec();
    reach
}

fn signed(reach: Reach) -> Reach {
    Reach {
        signed: Some(true),
        ..reach
    }
}

fn counts(report: &Report) -> [usize; 5] {
    [
        report.fitting,
        report.unnamed,
        report.unfollowed,
        report.untyped,
        report.refused.len(),
    ]
}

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
        at(0, 20),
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
        (at(0, 1), "thing.count, straddles fields"),
        (at(1, 1), "thing.count, straddles fields"),
        (at(2, 4), "thing.gain, straddles fields"),
        (at(7, 2), "thing.unknown_5, straddles fields"),
        (at(4, 2), "thing.low, straddles fields"),
        (stepped(at(0, 2), &[12]), "straddles fields"),
        (at(20, 2), "is outside every field"),
        (at(-2, 2), "is outside every field"),
        (at(12, 12), "is outside every field"),
        (at(2, 2), "extends the sign of the field the other way"),
    ];
    for (wrong, reason) in cases {
        let tree = Tree::of(vec![at(8, 2), wrong.clone()]);
        let report = tree.compare("layout-refused")??;
        assert_eq!(report.refused.len(), 1, "{wrong:?} {report:?}");
        assert!(report.refused[0].contains(reason), "{report:?}");
        assert!(!report.is_accepted());
        assert!(report.to_text().contains("status=REFUSED"));
        assert!(report.to_json().contains("\"accepted\": false"));
    }
    Ok(())
}

#[test]
fn what_the_types_do_not_say_is_counted_and_not_admitted() -> TestResult {
    let doubts = vec![
        at(5, 1),
        stepped(at(0, 2), &[1]),
        reach(Base::Unknown),
        at(8, 2),
    ];
    let doubts = doubts.into_iter().map(|reach| Reach {
        site: SECOND,
        ..reach
    });
    let report = Tree::of(doubts.collect()).compare("layout-doubt")??;
    assert_eq!(counts(&report), [1, 1, 1, 1, 0], "{report:?}");
    let report = Tree::of(vec![at(5, 1)]).compare("layout-nothing")??;
    assert!(!report.is_accepted());
    assert!(report.to_text().contains("nothing is proven"));
    Ok(())
}

#[test]
fn a_pointer_reaches_the_fields_of_what_it_aims_at() -> TestResult {
    let through = |base, offset, width| Reach {
        base,
        ..at(offset, width)
    };
    let argument = Base::Argument(Word::Register(0));
    let result = Base::Result(Some(place(Module::Arm9, FIRST)));
    let loaded = Base::Loaded(place(Module::Arm9, CHOSEN));
    for (offset, width, expected) in [(8, 2, 0), (8, 1, 3), (10, 2, 3)] {
        let tree = Tree {
            first: vec![Reach {
                site: FIRST,
                ..through(argument, offset, width)
            }],
            ..Tree::of(vec![
                through(result, offset, width),
                through(loaded, offset, width),
            ])
        };
        let report = tree.compare("layout-pointer")??;
        assert_eq!(
            report.refused.len(),
            expected,
            "{offset} {width} {report:?}"
        );
    }
    Ok(())
}

#[test]
fn a_sign_that_most_loads_contradict_is_refused() -> TestResult {
    let both = |right: usize, wrong: usize| {
        let sites = |count: usize, reach: Reach| {
            let steps = (0..count).map(move |index| vec![10; usize::from(index > 0)]);
            steps.map(move |steps| Reach {
                steps,
                ..reach.clone()
            })
        };
        let right = sites(right, signed(at(2, 2)));
        Tree::of(right.chain(sites(wrong, at(2, 2))).collect()).compare("layout-sign")
    };
    let report = both(2, 1)??;
    assert_eq!((report.converted, report.refused.len()), (1, 0));
    let report = both(1, 2)??;
    assert_eq!((report.converted, report.refused.len()), (0, 2));
    Ok(())
}

#[test]
fn a_false_field_is_refused() -> TestResult {
    let loads = || {
        vec![
            at(0, 2),
            signed(at(2, 2)),
            at(4, 1),
            stepped(at(8, 2), &[10]),
        ]
    };
    let wide = [
        field("count", 4, 0),
        field("low", 1, 4),
        field("last", 2, 8),
    ];
    let mut unsigned = fields();
    unsigned[1].signed = false;
    let mut moved = fields();
    moved[4].offset = 7;
    let cases = [
        (&wide[..], SIZE),
        (&unsigned, SIZE),
        (&moved, SIZE),
        (&fields(), 12),
    ];
    for (fields, size) in cases {
        let tree = Tree {
            second: loads(),
            ..Tree::new(fields, size)
        };
        let report = tree.compare("layout-false")??;
        assert!(!report.refused.is_empty(), "{report:?}");
    }
    Ok(())
}

#[test]
fn a_broken_object_or_list_of_symbols_is_refused() -> TestResult {
    let whole = object(&fields(), SIZE);
    for length in (0..whole.len()).step_by(7) {
        let tree = Tree {
            object: whole[..length].to_vec(),
            ..Tree::of(vec![at(8, 2)])
        };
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
        let tree = Tree {
            symbols: symbols.to_owned(),
            ..Tree::of(vec![at(8, 2)])
        };
        expect(refusal(tree.compare("layout-symbols")?), reason);
    }
    Ok(())
}

#[test]
fn a_changed_byte_never_breaks_the_reader() -> TestResult {
    let whole = object(&fields(), SIZE);
    for index in 0..whole.len() {
        let mut changed = whole.clone();
        changed[index] ^= 0xFF;
        let tree = Tree {
            object: changed,
            ..Tree::of(vec![at(8, 2)])
        };
        drop(tree.compare("layout-changed")?);
    }
    Ok(())
}

#[test]
fn an_excuse_covers_one_refused_instruction() -> TestResult {
    let judged = |justified, name: &str| {
        let elsewhere = Reach {
            site: FIRST,
            ..at(0, 1)
        };
        let beside = Reach {
            site: SECOND + 4,
            ..at(0, 1)
        };
        let mut tree = Tree::of(vec![at(8, 2), at(0, 1), beside]);
        tree.first = vec![elsewhere];
        tree.symbols = tree
            .symbols
            .replace("\nthings", "\nother 0x02000008\nthings");
        tree.justified = Some(justified);
        tree.compare(name)
    };
    let report = judged("access other 0x02000008 : A copy.\n", "excuse-one")??;
    assert_eq!((report.excused.len(), report.refused.len()), (1, 2));
    assert!(report.excused[0].contains("excused: A copy."), "{report:?}");
    assert!(
        report.refused[0].starts_with("arm9 0x02000000"),
        "{report:?}"
    );
    assert!(report.to_text().contains("excused=1 refused=2"));
    let all = "access choose 0x02000000 : A copy.\naccess other 0x02000008 : A copy.\n\
        access other 0x0200000c : A copy.\nresult choose : Another tool.\nstrict broken\n";
    let report = judged(all, "excuse-all")??;
    assert_eq!((report.excused.len(), report.refused.len()), (3, 0));
    assert!(report.is_accepted());
    Ok(())
}

#[test]
fn an_excuse_that_serves_nothing_is_refused() -> TestResult {
    let judged = |justified| {
        let mut tree = Tree::of(vec![at(8, 2)]);
        tree.symbols = tree
            .symbols
            .replace("\nthings", "\nother 0x02000008\nthings");
        tree.justified = Some(justified);
        tree.compare("excuse-refused")
    };
    for (line, reason) in [
        ("access other 0x02000008 : A copy.", "needs no excuse"),
        (
            "access nobody 0x02000008 : A copy.",
            "nobody names no function",
        ),
        (
            "access things 0x02000008 : A copy.",
            "things names no function",
        ),
        (
            "access other 0x0200000c : A copy.",
            "0x0200000c is no access of other",
        ),
    ] {
        let report = judged(line)??;
        let expected = "justified.txt: line 1: ";
        assert_eq!(report.refused.len(), 1, "{report:?}");
        assert!(report.refused[0].starts_with(expected), "{report:?}");
        assert!(report.refused[0].contains(reason), "{report:?}");
        assert!(!report.is_accepted());
    }
    for (text, reason) in [
        ("access other 0x02000008\n", "line 1: is not access"),
        ("access other 0x02000008 :  \n", "line 1: is not access"),
        (
            "access other 0x2000008 : A copy.\n",
            "line 1: is not access",
        ),
        ("excuse other\n", "line 1: starts with no known word"),
        (
            "access b 0x02000008 : A copy.\naccess b 0x02000008 : Again.\n",
            "line 2: is given twice or not sorted",
        ),
        (
            "access b 0x02000008 : A copy.\naccess a 0x02000008 : A copy.\n",
            "line 2: is given twice or not sorted",
        ),
    ] {
        expect(refusal(judged(text)?), reason);
    }
    Ok(())
}

#[test]
fn the_objects_lie_in_debug_unless_told_otherwise() -> TestResult {
    let (map, root) = Tree::of(vec![at(8, 2)]).install("layout-objects")?;
    let run = |options: &[&str]| {
        let mut command = Command::new(env!("CARGO_BIN_EXE_dqmj1-map"));
        let command = command.arg("accesses").args([map.path(), root.path()]);
        command.args(options).output()
    };
    assert_eq!(run(&[])?.status.code(), Some(0));
    fs::rename(root.join("debug"), root.join("elsewhere"))?;
    assert_eq!(run(&[])?.status.code(), Some(1));
    let elsewhere = root.join("elsewhere").display().to_string();
    assert_eq!(run(&["--objects", &elsewhere])?.status.code(), Some(0));
    assert_eq!(run(&["--objects"])?.status.code(), Some(2));
    Ok(())
}

#[test]
fn the_command_ends_with_one_on_a_refusal() -> TestResult {
    for (width, code, accepted) in [(2, 0, "true"), (1, 1, "false")] {
        let (map, root) = Tree::of(vec![at(8, 2), at(0, width)]).install("layout-command")?;
        let output = Command::new(env!("CARGO_BIN_EXE_dqmj1-map"))
            .arg("accesses")
            .args([map.path(), root.path()])
            .arg("--json")
            .output()?;
        assert_eq!(output.status.code(), Some(code), "{output:?}");
        let text = String::from_utf8(output.stdout)?;
        assert!(
            text.contains(&format!("\"accepted\": {accepted}")),
            "{text}"
        );
    }
    Ok(())
}
