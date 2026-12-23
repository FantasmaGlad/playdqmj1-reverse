use dqmj1_map::check::check;
use dqmj1_map::facts::Place;
use dqmj1_map::image::Module;

use crate::check::{NOTE, Sample, expect, function, place, refused, unknown};
use crate::support::{Scratch, TestResult, refusal};

const START_CODE: u32 = 0x0200_0800;
const OVERLAY: u32 = 0x0210_0000;

fn outsider(origin: &str) -> String {
    let note = NOTE.replace("first", "caller").replace("game\"", "sdk\"");
    let evidence = "The test bench compares it with the rules of the game: sample.";
    note.replace(evidence, "It names nothing.")
        .replace("sdk", origin)
}

fn calling(calls: Vec<Place>) -> impl FnOnce(&mut Sample) {
    move |map| {
        map.first().functions[1].calls = calls;
        let target = NOTE.replace("0x02000000", "0x02100000");
        map.annotate(Module::Overlay0, &[&target]);
    }
}

#[test]
fn only_the_game_calls_the_game() -> TestResult {
    let target = NOTE.replace("0x02000000", "0x02000008");
    let caller = NOTE.replace("first", "caller");
    let expected = "arm9: 0x02000000: not of the game, it calls arm9 0x02000008 of the game";
    for (name, caller) in [
        ("from-game", Some(caller)),
        ("from-unknown", Some(outsider("unknown"))),
        ("from-sdk", Some(outsider("sdk"))),
        ("from-library", Some(outsider("library"))),
        ("from-unnoted", None),
    ] {
        let mut sample = Sample::new();
        sample.first().functions[0].calls = vec![place(Module::Arm9, 0x0200_0008)];
        let entries: Vec<&str> = caller
            .iter()
            .map(String::as_str)
            .chain([&*target])
            .collect();
        sample.annotate(Module::Arm9, &entries);
        let scratch = Scratch::new(name)?;
        sample.write(&scratch)?;
        let result = check(scratch.path());
        if name == "from-game" {
            assert_eq!(result?.notes, 2);
        } else {
            expect(refusal(result), expected);
        }
    }
    Ok(())
}

#[test]
fn every_call_of_every_function_is_followed_into_its_own_module() {
    let expected = "arm9: 0x02000008: not of the game, it calls overlay0 0x02100000 of the game";
    let game = place(Module::Overlay0, OVERLAY);
    let harmless = place(Module::Arm9, 0x0200_0000);
    let ambiguous = unknown(OVERLAY + 8);
    for (name, calls) in [
        ("another-module", vec![game]),
        ("not-the-first", vec![harmless, game]),
        ("after-an-ambiguous-one", vec![ambiguous, game]),
    ] {
        expect(refused(name, calling(calls)), expected);
    }
}

#[test]
fn the_start_code_alone_calls_the_game_while_its_origin_is_unknown() -> TestResult {
    let start = |origin: &str, address: u32| {
        let mut sample = Sample::new();
        let facts = sample.first();
        facts.image.size = 0x820;
        facts.unattributed[0].size = 0x7E8;
        facts.functions.push(function(START_CODE, 16));
        facts.functions.push(function(START_CODE + 16, 16));
        let caller = facts.functions.iter_mut();
        let caller = caller.filter(|function| function.span.address == address);
        caller.for_each(|function| function.calls = vec![place(Module::Arm9, 0x0200_0000)]);
        let note = outsider(origin).replace("0x02000000", &format!("{address:#010x}"));
        sample.annotate(Module::Arm9, &[NOTE, &note]);
        sample
    };
    let scratch = Scratch::new("start")?;
    start("unknown", START_CODE).write(&scratch)?;
    assert_eq!(check(scratch.path())?.notes, 2);
    for (origin, address) in [("sdk", START_CODE), ("unknown", START_CODE + 16)] {
        let scratch = Scratch::new(&format!("start-{origin}"))?;
        start(origin, address).write(&scratch)?;
        expect(
            refusal(check(scratch.path())),
            &format!("arm9: {address:#010x}: not of the game, it calls arm9 0x02000000"),
        );
    }
    Ok(())
}
