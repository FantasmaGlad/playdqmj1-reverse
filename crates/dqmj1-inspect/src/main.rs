use std::env;
use std::error::Error;
use std::io::{self, Write};
use std::path::Path;
use std::process::ExitCode;

use dqmj1_extract::rom::read_rom;
use dqmj1_inspect::cli::{self, Command, View};
use dqmj1_inspect::{drive, format_files, format_fpk, format_header, format_overlays, format_sdat};
use playdqmj1_core::nds::Rom;

const WRONG_ARGUMENTS: u8 = 2;

fn show(rom: &Path, view: &View) -> Result<String, Box<dyn Error>> {
    let bytes = read_rom(rom)?;
    let rom = Rom::parse(&bytes)?;
    Ok(match view {
        View::Header => format_header(&rom),
        View::Overlays => format_overlays(&rom),
        View::Files { suffix } => format_files(&rom, suffix.as_deref()),
        View::Archive { path } => format_fpk(&rom, path)?,
        View::Sounds => format_sdat(&rom)?,
    })
}

fn serve(rom: &Path) -> Result<(), Box<dyn Error>> {
    let bytes = read_rom(rom)?;
    let rom = Rom::parse(&bytes)?;
    let read = |name: &str| drive::rom_section(&rom, name);
    Ok(drive::serve(read, io::stdin().lock(), io::stdout().lock())?)
}

fn execute(command: &Command) -> Result<(), Box<dyn Error>> {
    let output = match command {
        Command::Help => format!("{}\n", cli::USAGE),
        Command::Version => format!("{}\n", cli::VERSION),
        Command::Show { rom, view } => show(rom, view)?,
        Command::Drive { rom } => return serve(rom),
    };
    let mut stdout = io::stdout().lock();
    stdout.write_all(output.as_bytes())?;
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
