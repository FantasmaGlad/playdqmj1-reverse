use std::env;
use std::fs;
use std::io::{self, Write};
use std::process::ExitCode;

use dqmj1_inspect::eval::{
    eval_formula_cli, eval_init_cli, eval_init_sort_cli, eval_item_cli, eval_scout_cli,
};
use dqmj1_inspect::trace::parse_trace;
use dqmj1_inspect::verify::format_trace_report;
use dqmj1_inspect::{
    format_files, format_fpk, format_header, format_overlays, format_sdat, sample_save_slot_bytes,
};
use playdqmj1_core::nds::Rom;

const USAGE: &str = "usage: dqmj1-inspect <header|overlays|files|fpk|sdat|emit-sample-save|verify-battle-trace|eval-formula|eval-item|eval-scout|eval-init|eval-init-sort> [rom.nds] [args...]";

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
        "verify-battle-trace" => {
            let trace_path = rest.first().ok_or_else(|| {
                "usage: dqmj1-inspect verify-battle-trace <rom.nds> <trace.txt>".to_owned()
            })?;
            let raw =
                fs::read_to_string(trace_path).map_err(|err| format!("trace read error: {err}"))?;
            let trace = parse_trace(&raw)?;
            print!("{}", format_trace_report(rom, &trace)?);
        }
        "eval-formula" => print!("{}", eval_formula_cli(rom, rest)?),
        "eval-item" => print!("{}", eval_item_cli(rom, rest)?),
        "eval-scout" => print!("{}", eval_scout_cli(rest)?),
        "eval-init" => print!("{}", eval_init_cli(rom, rest)?),
        "eval-init-sort" => print!("{}", eval_init_sort_cli(rest)?),
        _ => return Err(USAGE.to_owned()),
    }
    Ok(())
}

fn run() -> Result<(), String> {
    let args: Vec<String> = env::args().skip(1).collect();
    let Some(cmd) = args.first().map(String::as_str) else {
        return Err(USAGE.to_owned());
    };
    if cmd == "emit-sample-save" {
        let bytes = sample_save_slot_bytes()?;
        io::stdout()
            .write_all(&bytes)
            .map_err(|err| format!("write error: {err}"))?;
        return Ok(());
    }
    let rom_path = args.get(1).ok_or_else(|| USAGE.to_owned())?;
    let bytes = fs::read(rom_path).map_err(|err| format!("read error: {err}"))?;
    let rom = Rom::parse(&bytes).map_err(|err| format!("nds error: {err}"))?;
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
