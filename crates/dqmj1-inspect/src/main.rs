use std::env;
use std::fs;
use std::io;
use std::process::ExitCode;

use dqmj1_inspect::{drive, format_files, format_fpk, format_header, format_overlays, format_sdat};
use playdqmj1_core::nds::Rom;

const USAGE: &str =
    "usage: dqmj1-inspect <header|overlays|files|fpk|sdat|drive> <rom.nds> [args...]";

fn run_with_rom(cmd: &str, rom: &Rom<'_>, rest: &[String]) -> Result<(), String> {
    match cmd {
        "header" => print!("{}", format_header(rom)),
        "overlays" => print!("{}", format_overlays(rom)),
        "sdat" => print!("{}", format_sdat(rom)?),
        "files" => {
            let ext = if rest.first().map(String::as_str) == Some("--ext") {
                rest.get(1).map(String::as_str)
            } else {
                None
            };
            print!("{}", format_files(rom, ext));
        }
        "fpk" => {
            let target = rest
                .first()
                .ok_or_else(|| "usage: dqmj1-inspect fpk <rom.nds> <nitrofs_path>".to_owned())?;
            let listing = format_fpk(rom, target).map_err(|err| format!("fpk error: {err}"))?;
            print!("{listing}");
        }
        _ => return Err(USAGE.to_owned()),
    }
    Ok(())
}

fn run() -> Result<(), String> {
    let args: Vec<String> = env::args().skip(1).collect();
    let Some(cmd) = args.first().map(String::as_str) else {
        return Err(USAGE.to_owned());
    };
    let rom_path = args.get(1).ok_or_else(|| USAGE.to_owned())?;
    let bytes = fs::read(rom_path).map_err(|err| format!("read error: {err}"))?;
    let rom = Rom::parse(&bytes).map_err(|err| format!("nds error: {err}"))?;
    if cmd == "drive" {
        let read = |name: &str| drive::rom_section(&rom, name);
        return drive::serve(read, io::stdin().lock(), io::stdout().lock());
    }
    let rest = args.get(2..).unwrap_or(&[]);
    run_with_rom(cmd, &rom, rest)
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(msg) => {
            eprintln!("error: {msg}");
            ExitCode::FAILURE
        }
    }
}
