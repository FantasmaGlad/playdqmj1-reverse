#[path = "../../dqmj1-extract/tests/extract/builder.rs"]
mod builder;

use std::fs::{self, File};
use std::process::{Command, Output};

use builder::{RomBuilder, TestResult, fpk};
use dqmj1_extract::rom::MAX_ROM_BYTES;
use dqmj1_inspect::cli::{USAGE, VERSION};
use dqmj1_inspect::{CORE_REV, format_files, format_fpk, format_header};
use playdqmj1_core::nds::{Rom, nds_crc16};

fn run(args: &[&str]) -> TestResult<Output> {
    let program = env!("CARGO_BIN_EXE_dqmj1-inspect");
    Ok(Command::new(program).args(args).output()?)
}

#[test]
fn wrong_arguments_exit_with_2_and_the_usage() -> TestResult {
    let cases: [(&[&str], &str); 12] = [
        (&[], "a command is required"),
        (&["header"], "<rom.nds> is missing"),
        (&["title", "rom.nds"], "unknown command title"),
        (&["header", "rom.nds", "extra"], "unexpected argument extra"),
        (&["fpk", "rom.nds"], "<path> is missing"),
        (&["fpk", "rom.nds", "a", "b"], "unexpected argument b"),
        (&["drive", "rom.nds", "x"], "unexpected argument x"),
        (&["files", "rom.nds", "--ext"], "--ext needs a suffix"),
        (
            &["files", "rom.nds", "--extension"],
            "unknown option --extension",
        ),
        (&["files", "rom.nds", "bin"], "unexpected argument bin"),
        (
            &["sdat", "rom.nds", "--ext", "bin"],
            "--ext does not apply to sdat",
        ),
        (&["-", "rom.nds"], "unknown option -"),
    ];
    for (args, message) in cases {
        let output = run(args)?;
        assert_eq!(output.status.code(), Some(2), "{args:?}");
        assert!(output.stdout.is_empty(), "{args:?}");
        let expected = format!("error: {message}\n{USAGE}\n");
        assert_eq!(String::from_utf8(output.stderr)?, expected);
    }
    Ok(())
}

#[test]
fn help_and_version_are_answered_without_a_rom() -> TestResult {
    for (args, expected) in [
        (&["--help"][..], USAGE),
        (&["files", "-h"], USAGE),
        (&["--version"], VERSION),
        (&["header", "absent.nds", "-V"], VERSION),
    ] {
        let output = run(args)?;
        assert!(output.status.success(), "{args:?}");
        assert_eq!(String::from_utf8(output.stdout)?, format!("{expected}\n"));
    }
    assert!(VERSION.ends_with(CORE_REV));
    Ok(())
}

#[test]
fn the_version_names_the_locked_revision_of_the_core() {
    let lock = include_str!("../../../Cargo.lock");
    assert_eq!(CORE_REV.len(), 40);
    assert!(lock.contains(&format!("playdqmj1-core?rev={CORE_REV}#{CORE_REV}\"")));
}

#[test]
fn a_file_larger_than_any_cartridge_is_refused_before_it_is_read() -> TestResult {
    let directory = std::env::temp_dir().join(format!("dqmj1-inspect-{}", std::process::id()));
    fs::create_dir(&directory)?;
    let large = directory.join("large.nds");
    File::create(&large)?.set_len(MAX_ROM_BYTES + 1)?;
    let output = run(&["header", &large.display().to_string()])?;
    fs::remove_dir_all(&directory)?;
    assert_eq!(output.status.code(), Some(1));
    let stderr = String::from_utf8(output.stderr)?;
    assert!(stderr.contains("larger than 536870912 bytes"), "{stderr}");
    Ok(())
}

#[test]
fn a_name_of_the_rom_cannot_write_a_line_of_the_report() -> TestResult {
    let archive = fpk(&[("in\nner.bin", b"x")])?;
    let mut bytes = RomBuilder::new().file("a.fpk", &archive).build()?;
    bytes[..12].copy_from_slice(b"J\nregion=USA");
    let header = nds_crc16(&bytes[..0x15E]);
    bytes[0x15E..0x160].copy_from_slice(&header.to_le_bytes());
    let rom = Rom::parse(&bytes)?;
    let shown = format_header(&rom);
    assert!(shown.starts_with("title=J\\nregion=USA\ngame_code=AJRP\nregion=EUR\n"));
    assert_eq!(format_files(&rom, None).lines().count(), 2);
    assert_eq!(format_files(&rom, Some("FPK")).lines().count(), 1);
    assert_eq!(format_fpk(&rom, "a.fpk")?, "in\\nner.bin\t0x30\t1\n");
    let absent = Err("the ROM holds no file \"b.fpk\"".to_owned());
    assert_eq!(format_fpk(&rom, "b.fpk"), absent);
    Ok(())
}
