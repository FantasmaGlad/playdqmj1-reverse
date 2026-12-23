use std::fs;
use std::process::Command as Process;

use dqmj1_map::MapError;
use dqmj1_map::files::facts_path;
use dqmj1_map::image::Module;
use dqmj1_map::pseudocode::write_pseudocode;

use crate::check::{NOTE, Sample, expect};
use crate::support::{Scratch, TestResult, refusal};

const GAME: &str = "void FUN_02000000(void)\n\n{\n  return;\n}\n";
const OTHER: &str = "void FUN_02000008(void)\n\n{\n  other();\n}\n";

struct Export(Scratch);

impl Export {
    fn new(name: &str) -> TestResult<Self> {
        let scratch = Scratch::new(name)?;
        let mut sample = Sample::new();
        sample.annotate(Module::Arm9, &[NOTE]);
        let kit = NOTE
            .replace("first", "second")
            .replace("0x02000000", "0x01ff8000")
            .replace("game\"", "sdk\"")
            .replace(
                "The test bench compares it with the rules of the game: sample.",
                "None.",
            );
        sample.annotate(Module::Arm9Itcm, &[&kit]);
        let map = Scratch::new(&format!("{name}-map"))?;
        sample.write(&map)?;
        fs::rename(map.path(), scratch.join("map"))?;
        fs::create_dir(map.path())?;
        Ok(Self(scratch))
    }

    fn write(&self, raw: &str) -> TestResult<Result<String, MapError>> {
        self.write_all(&[raw])
    }

    fn write_all(&self, raws: &[&str]) -> TestResult<Result<String, MapError>> {
        let mut paths = Vec::new();
        for (index, raw) in raws.iter().enumerate() {
            let path = self.0.join(&format!("raw-{index}.txt"));
            fs::write(&path, raw)?;
            paths.push(path);
        }
        let (map, out) = (self.0.join("map"), self.0.join("code"));
        Ok(write_pseudocode(&map, &out, &paths))
    }
}

fn raw(module: &str, functions: &[(u32, &str)]) -> String {
    let functions = functions.iter();
    let functions = functions.map(|(address, text)| format!("@ function {address:#010x}\n{text}"));
    let functions: Vec<String> = functions.collect();
    format!("@ module {module}\n{}@ end\n", functions.concat())
}

fn arm9(text: &str) -> String {
    raw("arm9", &[(0x0200_0000, text), (0x0200_0008, OTHER)])
}

#[test]
fn only_the_functions_of_the_game_are_written() -> TestResult {
    let export = Export::new("chosen")?;
    let report = export.write(&arm9(GAME))??;
    assert_eq!(report, "status=OK module=arm9 functions=1\n");
    let directory = export.0.join("code/arm9");
    let written: Vec<_> = fs::read_dir(&directory)?.collect::<Result<_, _>>()?;
    assert_eq!(written.len(), 1, "{written:?}");
    let text = fs::read_to_string(directory.join("0x02000000.c"))?;
    assert_eq!(text, format!("#pragma pseudocode raw\n\n{GAME}"));
    let kit = raw("arm9-itcm", &[(0x01FF_8000, OTHER), (0x01FF_8008, OTHER)]);
    expect(
        refusal(export.write(&kit)?),
        "arm9-itcm: no function of the game",
    );
    Ok(())
}

#[test]
fn a_character_becomes_its_number() -> TestResult {
    let export = Export::new("characters")?;
    let text = r"void f(void) { g('A','\n','\0','\\','\'','\x7f','\xff','\r','\t','\a','\b','\v','\f',' '); }";
    export.write(&arm9(&format!("{text}\n")))??;
    let written = fs::read_to_string(export.0.join("code/arm9/0x02000000.c"))?;
    let expected = "g(0x41,0x0a,0x00,0x5c,0x27,0x7f,0xff,0x0d,0x09,0x07,0x08,0x0b,0x0c,0x20);";
    assert!(written.contains(expected), "{written}");
    Ok(())
}

#[test]
fn a_text_a_comment_or_missing_code_refuses_everything() -> TestResult {
    let export = Export::new("texts")?;
    let remains = "arm9: 0x02000000: a text or a comment remains";
    for (text, reason) in [
        ("  f(\"text\");\n", remains),
        ("  f('ab');\n", remains),
        ("  f('\\x4');\n", remains),
        ("  /* text */\n", remains),
        ("  f(); // text\n", remains),
        ("  \\\n", remains),
        ("  f(\u{3042});\n", remains),
        (
            "  halt_baddata();\n",
            "it runs into code that is not loaded",
        ),
        ("\n", "its pseudocode is empty"),
        ("@ failed too long\n", "not decompiled, too long"),
    ] {
        expect(refusal(export.write(&arm9(text))?), reason);
        assert!(!export.0.join("code").exists(), "{text}");
    }
    Ok(())
}

#[test]
fn the_text_of_another_function_is_not_judged() -> TestResult {
    let export = Export::new("others")?;
    let failed = raw(
        "arm9",
        &[(0x0200_0000, GAME), (0x0200_0008, "@ failed too long\n")],
    );
    export.write(&failed)??;
    Ok(())
}

#[test]
fn a_file_of_a_former_export_never_stays() -> TestResult {
    let export = Export::new("former")?;
    let directory = export.0.join("code/arm9");
    fs::create_dir_all(&directory)?;
    fs::write(directory.join("0x02000008.c"), OTHER)?;
    expect(refusal(export.write(&arm9(GAME))?), "is not empty");
    assert!(!directory.join("0x02000000.c").exists());
    fs::remove_file(directory.join("0x02000008.c"))?;
    export.write(&arm9(GAME))??;
    Ok(())
}

#[test]
fn a_partial_or_foreign_file_is_refused() -> TestResult {
    let export = Export::new("partial")?;
    let whole = arm9(GAME);
    let cases = [
        (
            raw("arm9", &[(0x0200_0000, GAME)]),
            "arm9: 0x02000008: the file does not hold it",
        ),
        (
            raw("arm9", &[]),
            "arm9: 0x02000000: the file does not hold it",
        ),
        (
            whole.replace("0x02000008", "0x0200000c"),
            "arm9: 0x0200000c: the map holds no such function",
        ),
        (
            whole.replace("0x02000008", "0x02000000"),
            "0x02000000 is there twice",
        ),
        (whole.replace("0x02000008", "0x"), "is not an address"),
        (whole.replace("@ end\n", ""), "its last line is not the end"),
        (
            whole.replace("@ module arm9\n", ""),
            "its first line names no module",
        ),
        (
            whole.replace("arm9", "arm8"),
            "its first line names no module",
        ),
        (
            whole.replace("@ function 0x02000008", "@ what"),
            "unexpected line \"what\"",
        ),
        (String::new(), "its first line names no module"),
    ];
    for (raw, reason) in &cases {
        expect(refusal(export.write(raw)?), reason);
    }
    expect(
        refusal(export.write_all(&[&whole, &whole])?),
        "arm9: two files describe it",
    );
    assert!(!export.0.join("code").exists());
    Ok(())
}

#[test]
fn an_unreadable_map_or_directory_fails_the_command() -> TestResult {
    let export = Export::new("failing")?;
    fs::write(export.0.join("raw.txt"), arm9(GAME))?;
    let run = || {
        let mut command = Process::new(env!("CARGO_BIN_EXE_dqmj1-map"));
        command.arg("pseudocode");
        command.args(["map", "code", "raw.txt"].map(|name| export.0.join(name)));
        command.output()
    };
    fs::write(export.0.join("code"), "")?;
    let output = run()?;
    assert_eq!(output.status.code(), Some(1), "{output:?}");
    fs::remove_file(export.0.join("code"))?;
    let output = run()?;
    assert!(output.status.success(), "{output:?}");
    fs::remove_file(facts_path(&export.0.join("map"), Module::Overlay0))?;
    assert_eq!(run()?.status.code(), Some(1));
    Ok(())
}
