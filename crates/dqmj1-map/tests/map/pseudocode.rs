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

fn body(line: &str) -> String {
    format!("void FUN_02000000(void)\n\n{{\n  {line}\n}}\n")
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
    let text = r"g('A','\n','\0','\\','\'','\x7f','\xff','\r','\t','\a','\b','\v','\f',' ');";
    export.write(&arm9(&body(&text.replace('g', "FUN_02000008"))))??;
    let written = fs::read_to_string(export.0.join("code/arm9/0x02000000.c"))?;
    let expected =
        "FUN_02000008(0x41,0x0a,0x00,0x5c,0x27,0x7f,0xff,0x0d,0x09,0x07,0x08,0x0b,0x0c,0x20);";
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
            whole.replace("0x02000008", "0x+2000008"),
            "+2000008 is not an address",
        ),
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

#[test]
fn the_words_of_the_decompiler_are_admitted() -> TestResult {
    for (index, line) in [
        "uVar1 = *(undefined4 *)(&DAT_02075c80 + param_1 * 0x194) + 1U;",
        "_DAT_04000000 = _LAB_02191940 | 0xfU;",
        "(*(code *)PTR_FUN_02077944)(s_0221b594,PTR_s_0206ddc8,&PTR_DAT_021db3d8);",
        "ppuVar4 = (undefined **)(auStack_7a8 + local_c._0_1_);",
        "if ((bool)in_CY && SBORROW4(in_r3,unaff_r7) != CARRY4(extraout_r1,extraout_r1_00)) goto LAB_02000004;",
        "switch(in_stack_ffffffd0) { case 1: goto switchD_021c8f34_default; default: break; }",
        "func_0x0218ac60(CONCAT14(in_ZR,in_lr),SUB41(_local_18,0),uRam02208cec);",
        "do { iVar1 = iVar1 % 3 ^ ~uVar2; } while (iVar1 <= -1); return;",
    ]
    .iter()
    .enumerate()
    {
        let export = Export::new(&format!("words-{index}"))?;
        export.write(&arm9(&body(line)))??;
    }
    Ok(())
}

#[test]
fn a_word_that_the_decompiler_does_not_write_is_refused() -> TestResult {
    let export = Export::new("unknown")?;
    for (line, word) in [
        ("Bonjour tout le monde;", "Bonjour"),
        ("x = &s_Press_START_0207a000;", "x"),
        ("uVar1 = &s_Press_START_0207a000;", "s_Press_START_0207a000"),
        ("uVar1 = &s_Press_0207a000;", "s_Press_0207a000"),
        ("uVar1 = &PTR_s_Press_0207a000;", "PTR_s_Press_0207a000"),
        ("uVar1 = &u_Bonjour_0207a000;", "u_Bonjour_0207a000"),
        ("uVar1 = &DAT_0207a0001;", "DAT_0207a0001"),
        ("uVar1 = &s_0207A000;", "s_0207A000"),
        ("uVar1 = _0_1_;", "_0_1_"),
        ("#define TEXT 1", "#"),
        ("uVar1 = 1;\u{0}", "\\0"),
        ("uVar1\r= 1;", "\\r"),
        ("\tuVar1 = 1;", "\\t"),
        ("uVar1 = uVar2 ? 1 : 0;", "?"),
        ("uVar1 = 0x11111111222222223;", "0x11111111222222223"),
        ("uVar1 = 1.5f;", "5f"),
    ] {
        let reason = format!("{word}\" is not in the words of the export");
        expect(refusal(export.write(&arm9(&body(line)))?), &reason);
    }
    for line in [
        "char acStack_4 [3] = {0x41,0x42,0x43};",
        "char acStack_4 [2][2] = { {0x41,0x42},{0x43,0x44} };",
        "uVar1 = (char []){0x41,0x42}[0];",
        "uVar1 = (char [2]){0x41,0x42}[0];",
        "uVar1 = uVar2 [0] {0x41};",
        "FUN_02000008({0x41,0x42});",
    ] {
        let table = export.write(&arm9(&body(line)))?;
        expect(refusal(table), "a table of values remains");
    }
    let prefixed = export.write(&arm9(&body("uVar1 = L'a';")))?;
    expect(refusal(prefixed), "a text or a comment remains");
    assert!(!export.0.join("code").exists());
    Ok(())
}

#[test]
fn a_file_defines_the_function_at_its_address_and_nothing_else() -> TestResult {
    let export = Export::new("defines")?;
    let expected = "arm9: 0x02000000: its pseudocode is not that of one function at this address";
    let cases = [
        OTHER.replace("other", "FUN_02000000"),
        format!("{GAME}{}", OTHER.replace("other", "FUN_02000000")),
        format!("{GAME}\nvoid FUN_02000008(void);\n"),
        format!("int DAT_02000010;\n{GAME}"),
        GAME.replace("FUN_02000000(void)", "FUN_02000000"),
        GAME.replace("FUN_02000000(void)", "FUN_02000000 int(void)"),
        GAME.replace("FUN_02000000(void)", "FUN_02000000(FUN_02000008)"),
        GAME.replace("void FUN_", "void*FUN_"),
        GAME.replace("(void)\n", "(void) int\n"),
        GAME.replace("  return;\n}", "  return;"),
        GAME.replace("  return;", "  {"),
        GAME.replace("{\n  return;\n}", "  return;"),
    ];
    for text in cases {
        expect(refusal(export.write(&arm9(&text))?), expected);
    }
    Ok(())
}
