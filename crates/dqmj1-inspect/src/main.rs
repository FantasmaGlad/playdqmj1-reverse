use std::env;
use std::fs;
use std::process::ExitCode;

use dqmj1_inspect::{format_files, format_fpk, format_header, format_overlays};
use playdqmj1_core::nds::Rom;

fn run() -> Result<(), String> {
    let args: Vec<String> = env::args().skip(1).collect();
    let cmd = args.first().map(String::as_str);
    let rom_path = args.get(1).ok_or_else(|| {
        "usage: dqmj1-inspect <header|overlays|files|fpk> <rom.nds> [arg]".to_owned()
    })?;
    let bytes = fs::read(rom_path).map_err(|err| format!("read error: {err}"))?;
    let rom = Rom::parse(&bytes).map_err(|err| format!("nds error: {err}"))?;
    match cmd {
        Some("header") => print!("{}", format_header(&rom)),
        Some("overlays") => print!("{}", format_overlays(&rom)),
        Some("files") => {
            let ext = if args.get(2).map(String::as_str) == Some("--ext") {
                args.get(3).map(String::as_str)
            } else {
                None
            };
            print!("{}", format_files(&rom, ext));
        }
        Some("fpk") => {
            let target = args
                .get(2)
                .ok_or_else(|| "usage: dqmj1-inspect fpk <rom.nds> <nitrofs_path>".to_owned())?;
            let listing = format_fpk(&rom, target).map_err(|err| format!("fpk error: {err}"))?;
            print!("{listing}");
        }
        _ => {
            return Err(
                "usage: dqmj1-inspect <header|overlays|files|fpk> <rom.nds> [arg]".to_owned(),
            );
        }
    }
    Ok(())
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
