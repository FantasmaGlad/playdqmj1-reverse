use std::env;
use std::error::Error;
use std::io::{self, Write};
use std::process::ExitCode;

use dqmj1_extract::ExtractError;
use dqmj1_extract::cli::{self, Command};
use dqmj1_extract::tables::write_tables_path;
use dqmj1_extract::unpack::unpack_rom_path;
use dqmj1_extract::verify::verify_rom_path;

const WRONG_ARGUMENTS: u8 = 2;

fn run(command: &Command) -> Result<String, ExtractError> {
    Ok(match command {
        Command::Help => format!("{}\n", cli::USAGE),
        Command::Version => format!("{}\n", cli::VERSION),
        Command::Verify { rom } => format!("status=OK\n{}", verify_rom_path(rom)?),
        Command::Tables { rom, out_dir } => {
            format!("status=OK\n{}", write_tables_path(rom, out_dir)?)
        }
        Command::Unpack {
            rom,
            out_dir,
            options,
        } => format!("status=OK\n{}", unpack_rom_path(rom, out_dir, *options)?),
    })
}

fn execute(command: &Command) -> Result<(), Box<dyn Error>> {
    let report = run(command)?;
    let mut stdout = io::stdout().lock();
    stdout.write_all(report.as_bytes())?;
    Ok(stdout.flush()?)
}

fn main() -> ExitCode {
    let command = match cli::parse(env::args_os().skip(1)) {
        Ok(command) => command,
        Err(err) => {
            eprintln!("error: {err}");
            return ExitCode::from(WRONG_ARGUMENTS);
        }
    };
    match execute(&command) {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("error: {err}");
            ExitCode::FAILURE
        }
    }
}
