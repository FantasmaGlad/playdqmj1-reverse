use std::env;
use std::fs;
use std::io::{self, Write};
use std::process::ExitCode;

use dqmj1_inspect::{
    format_files, format_fpk, format_header, format_overlays, format_sdat, sample_save_slot_bytes,
};
use playdqmj1_core::nds::Rom;

fn run() -> Result<(), String> {
    let args: Vec<String> = env::args().skip(1).collect();
    let cmd = args.first().map(String::as_str);
    if cmd == Some("emit-sample-save") {
        let bytes = sample_save_slot_bytes()?;
        io::stdout()
            .write_all(&bytes)
            .map_err(|err| format!("write error: {err}"))?;
        return Ok(());
    }
    let rom_path = args.get(1).ok_or_else(|| {
        "usage: dqmj1-inspect <header|overlays|files|fpk|sdat|emit-sample-save> [rom.nds] [arg]"
            .to_owned()
    })?;
    let bytes = fs::read(rom_path).map_err(|err| format!("read error: {err}"))?;
    let rom = Rom::parse(&bytes).map_err(|err| format!("nds error: {err}"))?;
    match cmd {
        Some("header") => print!("{}", format_header(&rom)),
        Some("overlays") => print!("{}", format_overlays(&rom)),
        Some("sdat") => print!("{}", format_sdat(&rom)?),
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
                "usage: dqmj1-inspect <header|overlays|files|fpk|sdat|emit-sample-save> [rom.nds] [arg]"
                    .to_owned(),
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
