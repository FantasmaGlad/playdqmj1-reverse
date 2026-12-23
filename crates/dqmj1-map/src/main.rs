use std::env;
use std::error::Error;
use std::io::{self, Write};
use std::path::Path;
use std::process::ExitCode;

use dqmj1_map::check::{check, check_against, check_cartridge, check_facts};
use dqmj1_map::cli::{self, Command};
use dqmj1_map::compare::{compare, read_functions};
use dqmj1_map::facts::{self, Facts, call_order, pair};
use dqmj1_map::files::{
    facts_of, read_text, require_no_counterparts, with_rom, with_survey, write_facts, write_images,
    write_status,
};
use dqmj1_map::pseudocode::write_pseudocode;
use dqmj1_map::{MapError, report};
use playdqmj1_core::nds::Region;

const WRONG_ARGUMENTS: u8 = 2;

fn run(command: &Command) -> Result<String, Box<dyn Error>> {
    Ok(match command {
        Command::Help => format!("{}\n", cli::USAGE),
        Command::Version => format!("{}\n", cli::VERSION),
        Command::Facts { rom, map, japan } => {
            if japan.is_none() {
                require_no_counterparts(map)?;
            }
            let (facts, report) = describe(rom, japan.as_deref())?;
            write_facts(map, &facts)?;
            report
        }
        Command::Check { map, rom, japan } => {
            let counts = check(map)?;
            if let Some(rom) = rom {
                let (facts, _) = describe(rom, japan.as_deref())?;
                check_against(map, facts, japan.is_some())?;
                with_rom(rom, Region::Eur, |rom| check_cartridge(map, rom))?;
            }
            let (functions, notes) = (counts.functions, counts.notes);
            format!("status=OK functions={functions} notes={notes}\n")
        }
        Command::Status { map } => {
            write_status(map, check_facts(map)?.charted.values())?;
            String::new()
        }
        Command::Images { rom, out } => {
            with_survey(rom, Region::Eur, |survey| write_images(out, survey))?;
            String::new()
        }
        Command::Decode { rom, module } => with_survey(rom, Region::Eur, |survey| {
            report::instructions(survey, module)
        })?,
        Command::Compare { rom, others } => with_survey(rom, Region::Eur, |survey| {
            let texts = others.iter().map(|path| read_text(path));
            let found = read_functions(&texts.collect::<Result<Vec<_>, _>>()?)?;
            Ok(report::differences(&compare(survey, &found)))
        })?,
        Command::Pseudocode { map, out, raw } => write_pseudocode(map, out, raw)?,
    })
}

fn describe(rom: &Path, japan: Option<&Path>) -> Result<(Vec<Facts>, String), MapError> {
    let read = |path: &Path, region| {
        with_survey(path, region, |survey| {
            let facts = facts_of(survey);
            let report = report::counts(survey, &facts);
            let calls = call_order(survey);
            Ok((facts::RegionFacts { facts, calls }, report))
        })
    };
    let (mut ours, mut report) = read(rom, Region::Eur)?;
    if let Some(japan) = japan {
        let (theirs, _) = read(japan, Region::Jpn)?;
        report.push_str(&report::pairs(&pair(&mut ours, &theirs)));
    }
    Ok((ours.facts, report))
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
