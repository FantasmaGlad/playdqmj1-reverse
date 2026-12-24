use std::env;
use std::error::Error;
use std::io::{self, Write};
use std::process::ExitCode;

use dqmj1_link::actions::run;
use dqmj1_link::cartridge::EUROPEAN_ROM;
use dqmj1_link::cli::{self, Command};

const WRONG_ARGUMENTS: u8 = 2;

fn execute(command: &Command) -> Result<(), Box<dyn Error>> {
    let text = run(command, EUROPEAN_ROM)?;
    let mut stdout = io::stdout().lock();
    stdout.write_all(text.as_bytes())?;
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
