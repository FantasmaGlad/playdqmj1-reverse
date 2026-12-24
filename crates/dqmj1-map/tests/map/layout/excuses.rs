use std::fs;
use std::process::Command;

use super::{FIRST, SECOND, Tree, at, from, stepped};
use crate::check::expect;
use crate::support::{TestResult, refusal};
use dqmj1_map::flow::{Base, Word};

fn excused(lines: &[&str]) -> String {
    lines.join(
        "
",
    ) + "
"
}

const COPY: &str = "access other 0x02000008 thing.count across : A copy.";
const STRANGE: &str = "access other 0x0200000c things outside : A copy.";

#[test]
fn an_excuse_covers_one_refusal() -> TestResult {
    let judged = |lines: &[&str], name: &str| {
        let beside = |offset, width| from(SECOND + 4, at(0, 1).base, offset, width);
        let mut tree = Tree::of(vec![at(8, 2), at(0, 1), beside(0, 1), beside(20, 2)]);
        tree.first = vec![from(FIRST, at(0, 1).base, 0, 1)];
        tree.justified = Some(excused(lines));
        tree.compare(name)
    };
    let report = judged(&[COPY], "excuse-one")??;
    assert_eq!((report.excused.len(), report.refused.len()), (1, 3));
    assert!(report.excused[0].ends_with("straddles fields, excused: A copy."));
    assert!(report.to_text().contains(" excused=1 refused=3 "));
    let first = "access choose 0x02000000 thing.count across : A copy.";
    let others = ["result choose : Another tool.", "strict broken"];
    let again = "access other 0x0200000c thing.count across : A copy.";
    let all = [first, COPY, again, STRANGE, others[0], others[1]];
    let report = judged(&all, "excuse-all")??;
    assert_eq!((report.excused.len(), report.refused.len()), (4, 0));
    assert!(report.is_accepted());
    Ok(())
}

#[test]
fn an_excuse_names_the_refusal_that_the_tool_finds() -> TestResult {
    let judged = |line: &str| {
        let mut tree = Tree::of(vec![at(8, 2), at(0, 1)]);
        tree.justified = Some(excused(&[line]));
        tree.compare("excuse-named")
    };
    for (said, known) in [
        ("thing.gain across", "thing.count across"),
        ("thing.count outside", "thing.count across"),
        ("thing sign", "thing.count across"),
    ] {
        let line = format!("access other 0x02000008 {said} : A copy.");
        let report = judged(&line)??;
        let expected = format!("refused for {known}, not for {said}");
        assert_eq!(report.refused.len(), 2, "{report:?}");
        assert!(report.refused[0].ends_with(&expected), "{report:?}");
        assert_eq!(report.excused, [""; 0]);
    }
    Ok(())
}

#[test]
fn an_excuse_leaves_the_refusal_that_has_another_motive() -> TestResult {
    let mut tree = Tree::of(vec![at(8, 2), at(0, 1), stepped(at(0, 2), &[12])]);
    tree.justified = Some(excused(&[COPY]));
    let report = tree.compare("excuse-motive")??;
    assert_eq!((report.excused.len(), report.refused.len()), (1, 1));
    assert!(report.refused[0].contains("thing.count shape"));
    Ok(())
}

#[test]
fn an_excuse_that_serves_nothing_is_refused() -> TestResult {
    let judged = |lines: &[&str]| {
        let mut tree = Tree::of(vec![at(8, 2)]);
        tree.justified = Some(excused(lines));
        tree.compare("excuse-refused")
    };
    let end = "thing.last across : A copy.";
    for (place, reason) in [
        ("other 0x02000008", "needs no excuse"),
        ("nobody 0x02000008", "nobody names no function"),
        ("things 0x02000008", "things names no function"),
        ("other 0x0200000c", "0x0200000c is no access of other"),
    ] {
        let report = judged(&[&format!("access {place} {end}")])??;
        assert_eq!(report.refused.len(), 1, "{report:?}");
        assert!(report.refused[0].starts_with("justified.txt: line 1: "));
        assert!(report.refused[0].contains(reason), "{report:?}");
        assert!(!report.is_accepted());
    }
    for (lines, reason) in [
        (
            &["access other 0x02000008 : A copy."][..],
            "line 1: is not access",
        ),
        (
            &["access other 0x02000008 a across"],
            "line 1: is not access",
        ),
        (
            &["access other 0x02000008 a across :  "],
            "line 1: is not access",
        ),
        (
            &["access other 0x2000008 a across : A."],
            "line 1: is not access",
        ),
        (
            &["access other 0x02000008 a maybe : A."],
            "line 1: is not access",
        ),
        (&["excuse other"], "line 1: starts with no known word"),
        (&[COPY, COPY], "line 2: is given twice or not sorted"),
        (&[STRANGE, COPY], "line 2: is given twice or not sorted"),
    ] {
        expect(refusal(judged(lines)?), reason);
    }
    Ok(())
}

#[test]
fn the_report_counts_each_structure_and_the_bases_without_a_type() -> TestResult {
    let doubted = Base::Argument(Word::Register(3));
    let mut tree = Tree::of(vec![
        at(8, 2),
        at(0, 1),
        at(5, 1),
        from(SECOND, Base::Unknown, 0, 4),
    ]);
    tree.first = vec![from(FIRST, doubted, 0, 4), from(FIRST, doubted, 4, 4)];
    tree.justified = Some(excused(&[COPY]));
    let report = tree.compare("layout-report")??;
    let text = report.to_text();
    let lines: Vec<&str> = text.lines().collect();
    assert_eq!(
        lines[..4],
        [
            "thing: fitting=1 skipping=0 unnamed=1 unfollowed=0 converted=0 excused=1 refused=0",
            "other is declared in no object",
            "r3 of arm9 0x02000000 has no type: accesses=2",
            "unknown has no type: accesses=1",
        ]
    );
    let json = report.to_json();
    for part in [
        "\"owners\": [{\"name\": \"thing\", \"fitting\": 1, \"skipping\": 0, \"unnamed\": 1,",
        "{\"schema\": 3, \"accepted\": true, ",
        "\"undeclared\": [\"other\"]",
        "\"bases\": [{\"base\": \"r3 of arm9 0x02000000\", \"accesses\": 2}, ",
        "\"untyped\": 3,",
        "\"conversions\": []",
    ] {
        assert!(json.contains(part), "{part} {json}");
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
    let good = stepped(at(0, 2), &[10]);
    for (load, code, accepted) in [(good, 0, "true"), (at(0, 1), 1, "false")] {
        let (map, root) = Tree::of(vec![at(8, 2), load]).install("layout-command")?;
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
