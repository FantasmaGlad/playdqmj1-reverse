use dqmj1_map::check::check;
use dqmj1_map::image::Module;

use crate::check::{Sample, function, place, span, unknown};
use crate::evidence::{BENCH, note};
use crate::support::{Scratch, TestResult};

pub fn overlay_note(address: u32, evidence: &str) -> String {
    note(address, "function", "game", evidence)
}

pub fn check_overlay(name: &str, change: impl FnOnce(&mut Sample)) -> TestResult<String> {
    let mut sample = Sample::new();
    change(&mut sample);
    let scratch = Scratch::new(name)?;
    sample.write(&scratch)?;
    Ok(match check(scratch.path()) {
        Ok(_) => "accepted".to_owned(),
        Err(reason) => reason.to_string(),
    })
}

#[test]
fn a_reader_that_does_not_name_the_overlay_counts() -> TestResult {
    let data = 0x0210_0010;
    let evidence = "Uses the data at overlay0 0x02100010, among those of the game, which no function of the kit reaches.";
    let judged = |name, reader: Option<bool>| {
        check_overlay(name, |map| {
            map.modules[3].functions[0].reads = vec![place(Module::Overlay0, data)];
            map.annotate(Module::Overlay0, &[&overlay_note(0x0210_0000, evidence)]);
            let first = &mut map.first().functions[0];
            match reader {
                Some(true) => first.writes = vec![unknown(data)],
                Some(false) => first.reads = vec![unknown(data)],
                None => {}
            }
        })
    };
    assert_eq!(judged("overlay-alone", None)?, "accepted");
    for (name, writes) in [("overlay-read", false), ("overlay-written", true)] {
        let found = judged(name, Some(writes))?;
        let expected = "a function that is not of the game reaches the data";
        assert!(found.contains(expected), "{found}");
    }
    Ok(())
}

#[test]
fn only_the_runners_of_the_scripts_prove_a_command() -> TestResult {
    let (runner, target) = (0x021C_9824, 0x021C_9830);
    let resident = 0x0200_0008;
    let judged = |name, caller: u32, called: bool, target_is_resident: bool| {
        check_overlay(name, |map| {
            let facts = &mut map.modules[3];
            facts.image.size = 0x000D_0000;
            facts.functions = [runner, runner + 4, target]
                .map(|at| function(at, 4))
                .into();
            facts.data = vec![
                span(0x0210_0000, runner - 0x0210_0000),
                span(runner + 8, 4),
                span(target + 4, 0x0210_0000 + 0x000D_0000 - target - 4),
            ];
            facts.unattributed.clear();
            if called {
                let from = usize::from(caller != runner);
                facts.functions[from].calls = vec![
                    place(Module::Arm9, resident),
                    place(Module::Overlay0, target),
                ];
            }
            let evidence = format!(
                "overlay0 {caller:#010x}, a function of the game, calls it, and it works on the record of the event scripts, 0x10c bytes per thread at the offset 0x470."
            );
            let notes = [
                overlay_note(runner, BENCH),
                overlay_note(runner + 4, BENCH),
                overlay_note(target, &evidence),
            ];
            let [first, second, third] = notes.each_ref().map(String::as_str);
            if target_is_resident {
                let moved = third.replace(&format!("{target:#010x}"), &format!("{resident:#010x}"));
                map.annotate(Module::Overlay0, &[first, second]);
                map.annotate(Module::Arm9, &[&moved]);
            } else {
                map.annotate(Module::Overlay0, &[first, second, third]);
            }
        })
    };
    assert_eq!(judged("runner", runner, true, false)?, "accepted");
    let uncalled = judged("runner-uncalled", runner, false, false)?;
    assert!(uncalled.contains("the map has no such call"), "{uncalled}");
    let expected = "the function it cites does not run the scripts";
    let another = judged("runner-another", runner + 4, true, false)?;
    assert!(another.contains(expected), "{another}");
    let resident = judged("runner-resident", runner, true, true)?;
    assert!(resident.contains(expected), "{resident}");
    Ok(())
}
