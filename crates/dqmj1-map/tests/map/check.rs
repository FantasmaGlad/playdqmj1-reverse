use std::collections::BTreeMap;
use std::fs;

use dqmj1_map::MapError;
use dqmj1_map::check::{check, check_against};
use dqmj1_map::decode::Mode;
use dqmj1_map::facts::{Counterpart, Facts, FunctionFacts, Place, Span};
use dqmj1_map::files::{
    MAX_FILE_BYTES, STATUS, facts_path, notes_path, write_facts, write_reading,
};
use dqmj1_map::image::Module;

use crate::flow::idle;
use crate::support::{Scratch, TestResult, refusal, repository_map};

const DIGEST: &str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
pub const NOTE: &str = "{\"address\": \"0x02000000\", \"id\": \"first\", \"kind\": \"function\", \
    \"origin\": {\"value\": \"game\", \"evidence\": \"The test bench compares it with the rules of the game: \
    sample.\"}, \"summary\": \"A sample.\", \"bench\": \"sample\"}";

pub struct Sample {
    pub modules: Vec<Facts>,
    notes: Vec<(Module, String)>,
}

pub const fn span(address: u32, size: u32) -> Span {
    Span { address, size }
}

pub const fn place(module: Module, address: u32) -> Place {
    Place {
        module: Some(module),
        address,
    }
}

pub const fn unknown(address: u32) -> Place {
    Place {
        module: None,
        address,
    }
}

pub fn function(address: u32, size: u32) -> FunctionFacts {
    FunctionFacts {
        span: span(address, size),
        mode: Mode::Arm,
        signature: DIGEST.to_owned(),
        calls: Vec::new(),
        indirect_calls: Vec::new(),
        reads: Vec::new(),
        writes: Vec::new(),
        regions: BTreeMap::new(),
    }
}

fn base_of(module: Module) -> u32 {
    match module {
        Module::Arm9 => 0x0200_0000,
        Module::Arm9Itcm => 0x01FF_8000,
        Module::Arm9Dtcm | Module::Arm7Main => 0x027E_0000,
        Module::Overlay0 | Module::Overlay1 | Module::Overlay2 => 0x0210_0000,
        Module::Arm7 => 0x0238_0000,
        Module::Arm7Wram => 0x037F_8000,
    }
}

pub fn notes(module: Module, entries: &[&str]) -> (Module, String) {
    let entries: Vec<String> = entries.iter().map(|entry| format!("    {entry}")).collect();
    let text = format!(
        "{{\n  \"schema\": 1,\n  \"module\": \"{module}\",\n  \"entries\": [\n{}\n  ]\n}}\n",
        entries.join(",\n")
    );
    (module, text)
}

impl Sample {
    pub fn new() -> Self {
        let modules = Module::ALL.map(|module| {
            let base = base_of(module);
            Facts {
                module,
                sha256: DIGEST.to_owned(),
                image: span(base, 32),
                zeroed: 16,
                functions: vec![function(base, 8), function(base + 8, 8)],
                data: vec![span(base + 16, 8)],
                unattributed: vec![span(base + 24, 8)],
            }
        });
        Self {
            modules: modules.into(),
            notes: Vec::new(),
        }
    }

    pub fn first(&mut self) -> &mut Facts {
        &mut self.modules[0]
    }

    pub fn annotate(&mut self, module: Module, entries: &[&str]) {
        self.notes.push(notes(module, entries));
    }

    pub fn write(&self, scratch: &Scratch) -> TestResult {
        write_facts(scratch.path(), &self.modules)?;
        write_reading(scratch.path(), &idle(&self.modules))?;
        for (module, text) in &self.notes {
            fs::write(notes_path(scratch.path(), *module), text)?;
        }
        Ok(())
    }
}

pub fn refused(name: &str, change: impl FnOnce(&mut Sample)) -> TestResult<String> {
    let mut sample = Sample::new();
    change(&mut sample);
    let scratch = Scratch::new(name)?;
    sample.write(&scratch)?;
    refusal(check(scratch.path()))
}

#[track_caller]
pub fn expect(reason: TestResult<String>, expected: &str) {
    let reason = reason.map_err(|err| err.to_string());
    let found = reason
        .as_ref()
        .is_ok_and(|reason| reason.contains(expected));
    assert!(found, "{expected} is not in {reason:?}");
}

#[test]
fn the_published_map_keeps_every_rule() -> TestResult {
    let counts = check(&repository_map())?;
    assert!(counts.functions > 9_000, "{counts:?}");
    Ok(())
}

#[test]
fn a_consistent_map_is_accepted() -> TestResult {
    let mut sample = Sample::new();
    let shared = 0x0210_0000;
    let function = &mut sample.first().functions[0];
    function.calls = vec![
        unknown(shared),
        place(Module::Arm9Itcm, 0x01FF_8000),
        place(Module::Arm9, 0x0200_0008),
    ];
    function.calls.sort_unstable();
    function.reads = vec![unknown(shared + 20), place(Module::Arm9, 0x0200_0010)];
    function.writes = vec![place(Module::Arm9, 0x0200_0020)];
    function.indirect_calls = vec![0x0200_0004];
    let table = NOTE
        .replace("first", "second")
        .replace("function", "table")
        .replace("0x02000000", "0x02000010");
    let variable = NOTE
        .replace("first", "third")
        .replace("function", "variable")
        .replace("0x02000000", "0x02000024");
    sample.notes = vec![notes(Module::Arm9, &[NOTE, &table, &variable])];
    let scratch = Scratch::new("accepted")?;
    sample.write(&scratch)?;
    fs::write(scratch.join("README.md"), "The map.\n")?;
    let counts = check(scratch.path())?;
    assert_eq!((counts.functions, counts.notes), (18, 3));
    check_against(scratch.path(), sample.modules, true)?;
    Ok(())
}

#[test]
fn every_byte_belongs_to_one_span() {
    expect(
        refused("gap", |map| map.first().data[0].size = 4),
        "arm9: 0x02000014 to 0x02000018 belongs to nothing",
    );
    expect(
        refused("overlap", |map| map.first().functions[0].span.size = 12),
        "arm9: 0x02000008 overlaps what ends at 0x0200000c",
    );
    expect(
        refused("hidden", |map| map.first().unattributed.clear()),
        "arm9: the spans end at 0x02000018, the image at 0x02000020",
    );
    expect(
        refused("beyond", |map| map.first().unattributed[0].size = 12),
        "arm9: the spans end at 0x02000024, the image at 0x02000020",
    );
}

#[test]
fn entries_are_sorted() {
    expect(
        refused("functions", |map| map.first().functions.swap(0, 1)),
        "arm9: functions: 0x02000000 is not sorted",
    );
    let calls = vec![
        place(Module::Arm9, 0x0200_0008),
        place(Module::Arm9, 0x0200_0000),
    ];
    expect(
        refused("calls", |map| map.first().functions[0].calls = calls),
        "calls are not sorted",
    );
    expect(
        refused("sites", |map| {
            map.first().functions[0].indirect_calls = vec![0x0200_0004, 0x0200_0000];
        }),
        "indirect_calls are not sorted",
    );
}

#[test]
fn a_call_aims_at_the_start_of_a_function() {
    let cases = [
        (place(Module::Arm9, 0x0200_0004), "inside a function"),
        (
            place(Module::Arm9, 0x0200_0010),
            "not the start of a function",
        ),
        (place(Module::Arm9, 0x0300_0000), "outside the module"),
        (place(Module::Arm7, 0x0238_0000), "never loaded beside"),
        (unknown(0x0200_0000), "a single module holds it"),
        (unknown(0x0800_0000), "no module holds it"),
    ];
    for (call, reason) in cases {
        expect(
            refused("aim", |map| map.first().functions[1].calls = vec![call]),
            reason,
        );
    }
}

#[test]
fn an_overlay_never_reaches_another_one() {
    expect(
        refused("overlays", |map| {
            map.modules[3].functions[0].calls = vec![place(Module::Overlay1, 0x0210_0000)];
        }),
        "never loaded beside",
    );
}

#[test]
fn a_call_that_a_single_overlay_explains_is_named() {
    expect(
        refused("explained", |map| {
            map.first().functions[0].calls = vec![unknown(0x0210_0008)];
            for overlay in [3, 4] {
                map.modules[overlay].functions.pop();
                map.modules[overlay].functions[0].span.size = 16;
            }
        }),
        "a single module starts a function there",
    );
}

#[test]
fn data_is_not_read_inside_a_function() {
    expect(
        refused("reads", |map| {
            map.first().functions[1].reads = vec![place(Module::Arm9, 0x0200_0004)];
        }),
        "reads 0x02000004: inside a function",
    );
    expect(
        refused("writes", |map| {
            map.first().functions[1].writes = vec![place(Module::Arm9, 0x0200_0030)];
        }),
        "writes 0x02000030: outside the module",
    );
}

#[test]
fn a_function_is_aligned_and_holds_its_indirect_calls() {
    expect(
        refused("aligned", |map| {
            map.first().functions[0].span.size = 6;
            map.first().functions[1].span = span(0x0200_0006, 10);
        }),
        "0x02000006: not aligned for arm",
    );
    expect(
        refused("site", |map| {
            map.first().functions[0].indirect_calls = vec![0x0200_0008];
        }),
        "indirect call at 0x02000008 is outside",
    );
}

#[test]
fn the_sound_processor_has_no_unknown_place() {
    for name in ["calls", "reads"] {
        expect(
            refused("sound", |map| {
                let function = &mut map.modules[6].functions[0];
                let places = vec![unknown(0x1234)];
                match name {
                    "calls" => function.calls = places,
                    _ => function.reads = places,
                }
            }),
            &format!("arm7: 0x02380000: {name} 0x00001234: no module holds it"),
        );
    }
}

#[test]
fn an_unknown_call_aims_at_a_function_of_two_overlays() {
    expect(
        refused("nowhere", |map| {
            map.first().functions[0].calls = vec![unknown(0x0210_0004)];
        }),
        "calls 0x02100004: no module starts a function there",
    );
}

#[test]
fn modules_loaded_together_are_apart_in_memory() {
    expect(
        refused("zeroed", |map| map.first().zeroed = 0x0070_0000),
        "arm9: overlaps overlay0 in memory",
    );
    expect(
        refused("beyond-memory", |map| map.first().zeroed = u32::MAX),
        "arm9: the module ends beyond the address space",
    );
}

#[test]
fn a_large_file_is_refused_before_it_is_read() -> TestResult {
    let scratch = Scratch::new("large")?;
    Sample::new().write(&scratch)?;
    let path = facts_path(scratch.path(), Module::Arm9);
    fs::File::create(&path)?.set_len(MAX_FILE_BYTES + 1)?;
    expect(refusal(check(scratch.path())), "larger than 8 MiB");
    Ok(())
}

#[test]
fn a_long_list_of_refusals_is_cut() {
    let reasons = (0..60).map(|index| format!("reason {index}."));
    let shown = MapError::Refused(reasons.collect()).to_string();
    assert!(shown.starts_with("60 refusals\nreason 0."), "{shown}");
    assert!(shown.ends_with("reason 49."), "{shown}");
}

#[test]
fn the_schema_is_enforced() {
    expect(
        refused("signature", |map| {
            map.first().functions[0].signature = "00".to_owned();
        }),
        "arm9: facts.json/functions/0/signature: \"00\" breaks pattern",
    );
    expect(
        refused("empty", |map| map.first().functions[0].span.size = 0),
        "/functions/0/size: 0 breaks minimum 1",
    );
    expect(
        refused("region", |map| {
            let counterpart = Counterpart {
                address: 0,
                size: 1,
                signature: DIGEST.to_owned(),
            };
            let regions = &mut map.first().functions[0].regions;
            regions.insert("usa".to_owned(), counterpart);
        }),
        "unknown member usa",
    );
}

#[test]
fn notes_name_real_entries_once() {
    let second = NOTE.replace("0x02000000", "0x02000008");
    let cases = [
        (
            vec![NOTE.to_owned(), second.clone()],
            "already names an entry of arm9",
        ),
        (
            vec![second.replace("first", "other"), NOTE.to_owned()],
            "is not sorted",
        ),
        (
            vec![NOTE.replace("0x02000000", "0x02000004")],
            "is not the place of a function",
        ),
        (
            vec![NOTE.replace("function", "table")],
            "is not the place of a table",
        ),
        (
            vec![
                NOTE.replace("function", "variable")
                    .replace("0x02000000", "0x02000018"),
            ],
            "is not the place of a variable",
        ),
        (
            vec![
                NOTE.replace("function", "table")
                    .replace("0x02000000", "0x02000024"),
            ],
            "is not the place of a table",
        ),
        (
            vec![NOTE.replace("first", "arm9_02000004")],
            "takes the name of another unnamed entry",
        ),
        (
            vec![NOTE.replace("first", "overlay0_02000000")],
            "takes the name of another unnamed entry",
        ),
        (
            vec![NOTE.replace("first", "arm9_data_02000000")],
            "takes the name of another unnamed entry",
        ),
        (
            vec![NOTE.replace("first", "unresolved_02000000")],
            "takes the name of another unnamed entry",
        ),
        (vec![NOTE.replace("game", "guess")], "breaks enum"),
        (vec![NOTE.replace("first", "First")], "breaks pattern"),
        (
            vec![NOTE.replace("\", \"id", "\",  \"id")],
            "not written one entry per line",
        ),
        (
            vec![NOTE.replace(
                "The test bench compares it with the rules of the game: sample.",
                "",
            )],
            "breaks minLength",
        ),
        (
            vec![NOTE.to_owned(), NOTE.replace("first", "other")],
            "is not sorted",
        ),
        (
            vec![
                NOTE.replace("first", "arm9_02000010")
                    .replace("function", "variable")
                    .replace("0x02000000", "0x02000010"),
            ],
            "takes the name of another unnamed entry",
        ),
        (
            vec![NOTE.replace("first", "arm9_itcm_01ff8000")],
            "takes the name of another unnamed entry",
        ),
    ];
    for (entries, reason) in cases {
        let entries: Vec<&str> = entries.iter().map(String::as_str).collect();
        expect(
            refused("notes", |map| {
                map.notes = vec![notes(Module::Arm9, &entries)];
            }),
            reason,
        );
    }
}

#[test]
fn a_function_keeps_its_default_name() -> TestResult {
    let mut sample = Sample::new();
    let note = NOTE.replace("first", "arm9_02000000");
    let longer = NOTE
        .replace("first", "arm9_020000080")
        .replace("0x02000000", "0x02000008");
    sample.annotate(Module::Arm9, &[&note, &longer]);
    let hyphen = NOTE
        .replace("first", "arm9_itcm_01ff8000")
        .replace("0x02000000", "0x01ff8000");
    sample.annotate(Module::Arm9Itcm, &[&hyphen]);
    let scratch = Scratch::new("default")?;
    sample.write(&scratch)?;
    assert_eq!(check(scratch.path())?.notes, 3);
    Ok(())
}

#[test]
fn a_name_is_unique_across_modules() {
    let other = NOTE.replace("0x02000000", "0x01ff8000");
    expect(
        refused("names", |map| {
            map.notes = vec![
                notes(Module::Arm9, &[NOTE]),
                notes(Module::Arm9Itcm, &[&other]),
            ];
        }),
        "arm9-itcm: note first already names an entry of arm9",
    );
    expect(
        refused("owner", |map| {
            let (_, text) = notes(Module::Arm9Itcm, &[NOTE]);
            map.notes = vec![(Module::Arm9, text)];
        }),
        "notes.json describes another module",
    );
}

#[test]
fn files_outside_the_map_or_missing_are_refused() -> TestResult {
    let sample = Sample::new();
    let scratch = Scratch::new("files")?;
    sample.write(&scratch)?;
    fs::write(scratch.join("arm9/rom.bin"), "")?;
    fs::write(scratch.join("other.txt"), "")?;
    let reason = refusal(check(scratch.path()))?;
    assert!(
        reason.contains("rom.bin is not part of the map"),
        "{reason}"
    );
    assert!(
        reason.contains("other.txt: not part of the map"),
        "{reason}"
    );
    fs::remove_file(facts_path(scratch.path(), Module::Overlay2))?;
    let reason = refusal(check(scratch.path()))?;
    assert!(reason.contains("overlay2"), "{reason}");
    Ok(())
}

#[test]
fn a_misplaced_or_edited_file_is_refused() -> TestResult {
    let sample = Sample::new();
    let scratch = Scratch::new("edited")?;
    sample.write(&scratch)?;
    let path = facts_path(scratch.path(), Module::Arm9);
    let text = fs::read_to_string(&path)?;
    fs::write(&path, text.replace("\n    {", "\n      {"))?;
    expect(
        refusal(check(scratch.path())),
        "not written one entry per line",
    );
    fs::write(&path, [0xFF, 0xFE])?;
    expect(refusal(check(scratch.path())), "not UTF-8");
    fs::copy(facts_path(scratch.path(), Module::Arm7), &path)?;
    expect(refusal(check(scratch.path())), "describes another module");
    Ok(())
}

#[test]
fn the_status_says_no_more_than_the_map_proves() -> TestResult {
    let scratch = Scratch::new("status")?;
    Sample::new().write(&scratch)?;
    let path = scratch.join(STATUS);
    let text = fs::read_to_string(&path)?;
    let first =
        "    {\"module\": \"arm9\", \"address\": \"0x02000000\", \"value\": \"located\"},\n";
    assert!(text.contains(first), "{text}");
    let cases = [
        (
            text.replacen("located", "proven", 1),
            "line 5 differs from what the map proves",
        ),
        (
            text.replace(first, ""),
            "line 5 differs from what the map proves",
        ),
        (text.replacen("located", "guessed", 1), "breaks enum"),
        (
            text.replace("\"core_revision\": \"", "\"core_revision\": \"0"),
            "breaks pattern",
        ),
    ];
    for (changed, reason) in cases {
        fs::write(&path, changed)?;
        expect(refusal(check(scratch.path())), reason);
    }
    fs::remove_file(&path)?;
    expect(refusal(check(scratch.path())), "status.json");
    Ok(())
}

#[test]
fn a_map_that_differs_from_the_rom_is_refused() -> TestResult {
    let mut sample = Sample::new();
    let scratch = Scratch::new("differs")?;
    sample.write(&scratch)?;
    sample.first().functions[1].reads = vec![place(Module::Arm9, 0x0200_0010)];
    let reason = refusal(check_against(scratch.path(), sample.modules, true))?;
    assert!(
        reason.contains("arm9: facts.json line 7 differs from the ROM"),
        "{reason}"
    );
    Ok(())
}
