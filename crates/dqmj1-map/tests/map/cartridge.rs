use std::fs;

use dqmj1_map::check::{check, check_cartridge};
use dqmj1_map::files::{facts_of, notes_path, with_rom, with_survey, write_facts, write_reading};
use dqmj1_map::flow::read;
use dqmj1_map::image::Module;
use playdqmj1_core::nds::Region;

use crate::assembly::{POP, PUSH, RETURN, literal};
use crate::builder::{OVERLAY, RomSample};
use crate::check::{NOTE, expect, notes};
use crate::support::{Scratch, TestResult, refusal};

const DATA: u32 = OVERLAY + 16;
const TARGET: u32 = OVERLAY + 40;
const FILE: &str = "Names a file of the cartridge, whose name is at 0x02100010.";
const TEXT: &str = "Names the kit or the library, text at 0x02100010.";
const TABLE: &str = "The table at 0x02100010, which overlay2 0x02100000 of the game reads, holds its address at 0x02100018.";

fn code(data: [&[u8; 4]; 4]) -> Vec<u32> {
    let load = literal(0, OVERLAY + 4, OVERLAY + 12);
    let mut code = vec![PUSH, load, POP, DATA];
    code.extend(data.map(|word| u32::from_le_bytes(*word)));
    code.extend([OVERLAY, TARGET, RETURN]);
    code
}

fn note(origin: &str, evidence: &str) -> String {
    let bench = "The test bench compares it with the rules of the game: sample.";
    NOTE.replace(bench, evidence)
        .replace("0x02000000", "0x02100000")
        .replace("\"game\"", &format!("\"{origin}\""))
        .replace("\"first\"", &format!("\"{origin}_{}\"", evidence.len()))
}

fn judge(name: &str, data: [&[u8; 4]; 4], entries: &[&str]) -> TestResult<Result<(), String>> {
    let mut sample = RomSample::new();
    sample.file = Some("Data_07.binE");
    for overlay in &mut sample.overlays {
        overlay.code = code(data);
        overlay.announced = overlay.code.len() * 4;
        overlay.initializers = (OVERLAY + 32, OVERLAY + 40);
    }
    let scratch = Scratch::new(name)?;
    let (rom, map) = (scratch.join("game.nds"), scratch.join("map"));
    fs::write(&rom, sample.build()?)?;
    let (facts, reading) = with_survey(&rom, Region::Eur, |survey| {
        Ok((facts_of(survey), read(survey)))
    })?;
    write_facts(&map, &facts)?;
    write_reading(&map, &reading)?;
    let (module, text) = notes(Module::Overlay2, entries);
    fs::write(notes_path(&map, module), text)?;
    check(&map)?;
    let result = with_rom(&rom, Region::Eur, |rom| check_cartridge(&map, rom));
    Ok(result.map_err(|reason| reason.to_string()))
}

#[test]
fn the_rom_holds_the_names_that_the_evidence_cites() -> TestResult {
    let cases: [([&[u8; 4]; 4], &str, bool); 9] = [
        ([b"Data", b"_07.", b"binE", b"\0\0\0\0"], FILE, true),
        ([b"data", b"_%.2", b"d.bi", b"n%c\0"], FILE, true),
        ([b"DATA", b"_07\0", b"\0\0\0\0", b"\0\0\0\0"], FILE, true),
        ([b"%s.b", b"in%c", b"\0\0\0\0", b"\0\0\0\0"], FILE, true),
        ([b"Data", b"_08.", b"binE", b"\0\0\0\0"], FILE, false),
        ([b"Data", b"_07.", b"bin\0", b"\0\0\0\0"], FILE, false),
        ([b"%s.b", b"in%c", b"%c\0\0", b"\0\0\0\0"], FILE, false),
        ([b"\x01\x02\x03\x04"; 4], FILE, false),
        ([b"Data"; 4], FILE, false),
    ];
    for (index, (data, evidence, accepted)) in cases.into_iter().enumerate() {
        let result = judge(&format!("file-{index}"), data, &[&note("game", evidence)])?;
        if accepted {
            assert_eq!(result, Ok(()), "{data:?}");
        } else {
            let reason = result.err().ok_or("accepted")?;
            let expected = "note on 0x02100000: overlay2 0x02100010 names no file";
            assert!(reason.contains(expected), "{data:?}: {reason}");
        }
    }
    Ok(())
}

#[test]
fn the_rom_holds_the_texts_that_the_evidence_cites() -> TestResult {
    let text = note("sdk", TEXT);
    let named = [b"[SDK", b"+NIN", b"]\0\0\0", b"\0\0\0\0"];
    assert_eq!(judge("text", named, &[&text])?, Ok(()));
    for (name, data) in [
        ("text-short", [b"ab\0\0"; 4]),
        ("text-bytes", [b"ab\x01\0"; 4]),
        ("text-accent", [b"ab\xC3\0"; 4]),
    ] {
        let reason = judge(name, data, &[&text])?.err().ok_or("accepted")?;
        assert!(reason.contains("holds no text"), "{reason}");
    }
    Ok(())
}

#[test]
fn the_rom_holds_the_addresses_of_the_tables() -> TestResult {
    let reader = NOTE.replace("0x02000000", "0x02100000");
    let entry = NOTE
        .replace("0x02000000", "0x02100028")
        .replace("\"first\"", "\"condition_2\"")
        .replace(
            "A sample.",
            "Condition 2. The table at 0x02100010 holds it.",
        );
    let table = note("game", TABLE).replace("\"0x02100000\"", "\"0x02100028\"");
    let kit = TABLE.replace("of the game", "of the kit");
    let kit = note("sdk", &kit).replace("\"0x02100000\"", "\"0x02100028\"");
    let of_the_kit = note("sdk", "It names nothing.");
    let function = &TARGET.to_le_bytes();
    let thumb = &(TARGET + 1).to_le_bytes();
    let other = &OVERLAY.to_le_bytes();
    let cases = [(&reader, entry), (&reader, table), (&of_the_kit, kit)];
    for (index, (reader, note)) in cases.iter().enumerate() {
        for (name, word, accepted) in [
            ("arm", function, true),
            ("thumb", thumb, true),
            ("other", other, false),
        ] {
            let data = [other, other, word, other];
            let result = judge(&format!("table-{index}-{name}"), data, &[reader, note])?;
            if accepted {
                assert_eq!(result, Ok(()), "{name}");
            } else {
                expect(
                    refusal(result.map_err(std::io::Error::other)),
                    "overlay2: note on 0x02100028: overlay2 0x02100018 holds another address",
                );
            }
        }
    }
    Ok(())
}
