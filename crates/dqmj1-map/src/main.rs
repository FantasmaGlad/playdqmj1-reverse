use std::env;
use std::error::Error;
use std::io::{self, Write};
use std::path::Path;
use std::process::ExitCode;

use dqmj1_map::check::{check, check_against, check_cartridge, check_facts, check_reading_against};
use dqmj1_map::cli::{self, Command};
use dqmj1_map::compare::{compare, read_functions};
use dqmj1_map::facts::{self, Facts, call_order, pair};
use dqmj1_map::files::{
    facts_of, read_text, require_no_counterparts, with_rom, with_survey, write_facts, write_images,
    write_reading, write_status,
};
use dqmj1_map::flow::{self, Reading};
use dqmj1_map::pseudocode::write_pseudocode;
use dqmj1_map::survey::Survey;
use dqmj1_map::{MapError, layout, report};
use playdqmj1_core::nds::Region;

const WRONG_ARGUMENTS: u8 = 2;

fn run(command: &Command) -> Result<(String, bool), Box<dyn Error>> {
    let report = match command {
        Command::Help => format!("{}\n", cli::USAGE),
        Command::Version => format!("{}\n", cli::VERSION),
        Command::Facts { rom, map, japan } => {
            if japan.is_none() {
                require_no_counterparts(map)?;
            }
            let found = describe(rom, japan.as_deref())?;
            write_facts(map, &found.facts)?;
            write_reading(map, &found.reading)?;
            found.report
        }
        Command::Check { map, rom, japan } => {
            let counts = check(map)?;
            if let Some(rom) = rom {
                let found = describe(rom, japan.as_deref())?;
                check_against(map, found.facts, japan.is_some())?;
                check_reading_against(map, &found.reading)?;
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
        Command::Accesses {
            map,
            tree,
            objects,
            json,
        } => return compare_types(map, tree, objects, *json),
        Command::Pseudocode { map, out, raw } => write_pseudocode(map, out, raw)?,
    };
    Ok((report, true))
}

fn compare_types(
    map: &Path,
    tree: &Path,
    objects: &Path,
    json: bool,
) -> Result<(String, bool), Box<dyn Error>> {
    let report = layout::compare(map, tree, objects)?;
    let text = if json {
        report.to_json()
    } else {
        report.to_text()
    };
    Ok((text, report.is_accepted()))
}

struct Found {
    facts: Vec<Facts>,
    reading: Reading,
    report: String,
}

fn describe(rom: &Path, japan: Option<&Path>) -> Result<Found, MapError> {
    let region_facts = |survey: &Survey<'_>| {
        let calls = call_order(survey);
        let facts = facts_of(survey);
        facts::RegionFacts { facts, calls }
    };
    let (mut ours, reading, mut report) = with_survey(rom, Region::Eur, |survey| {
        let ours = region_facts(survey);
        let report = report::counts(survey, &ours.facts);
        Ok((ours, flow::read(survey), report))
    })?;
    if let Some(japan) = japan {
        let theirs = with_survey(japan, Region::Jpn, |survey| Ok(region_facts(survey)))?;
        report.push_str(&report::pairs(&pair(&mut ours, &theirs)));
    }
    let facts = ours.facts;
    Ok(Found {
        facts,
        reading,
        report,
    })
}

fn execute(command: &Command) -> Result<bool, Box<dyn Error>> {
    let (report, accepted) = run(command)?;
    let mut stdout = io::stdout().lock();
    stdout.write_all(report.as_bytes())?;
    stdout.flush()?;
    Ok(accepted)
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
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::FAILURE,
        Err(err) => {
            eprintln!("error: {err}");
            ExitCode::FAILURE
        }
    }
}
