use std::fs::{self, File};
use std::io::Read;
use std::path::{Path, PathBuf};

use crate::LinkError;
use crate::cartridge::{Cartridge, Changes, Startup};
use crate::chart::Chart;
use crate::cli::{Action, Command, Paths, USAGE, VERSION};
use crate::hybrid::{self, Installed};
use crate::memory::Memory;
use crate::object;
use crate::output::{Staged, Workshop, write_text};
use crate::report::{OPENING, Report, description};
use crate::symbols::Symbols;

pub fn run(command: &Command, expected: &str) -> Result<String, LinkError> {
    let report = match &command.action {
        Action::Help => return Ok(format!("{USAGE}\n")),
        Action::Version => return Ok(format!("{VERSION}\n")),
        Action::Original { rom, out } => original(rom, out, expected)?,
        Action::Hybrid { paths } => hybrid(paths, expected)?,
    };
    Ok(report.print(command.as_json))
}

fn require_other_file(rom: &Path, out: &Path) -> Result<(), LinkError> {
    let source = fs::canonicalize(rom).map_err(LinkError::at(rom))?;
    if fs::exists(out).map_err(LinkError::at(out))? {
        let target = fs::canonicalize(out).map_err(LinkError::at(out))?;
        if source == target {
            return Err(LinkError::refused("the ROM would be written over itself"));
        }
    }
    Ok(())
}

fn original(rom: &Path, out: &Path, expected: &str) -> Result<Report, LinkError> {
    require_other_file(rom, out)?;
    let cartridge = Cartridge::open(rom, expected)?;
    let (startup, memory) = cartridge.load()?;
    let changes = cartridge.changes(&startup, &memory)?;
    let mut staged = Staged::new(out)?;
    let built = cartridge.store(&changes, &mut staged)?;
    if built != cartridge.digest() {
        return Err(LinkError::refused(format!(
            "the ROM built again is {built}"
        )));
    }
    staged.publish()?;
    Ok(Report::new("OK", "original")
        .text("rom", cartridge.digest())
        .text("built", built))
}

struct Bench {
    cartridge: Cartridge,
    startup: Startup,
    original: Memory,
    chart: Chart,
    symbols: Symbols,
}

impl Bench {
    fn open(rom: &Path, tree: &Path, map: &Path, expected: &str) -> Result<Self, LinkError> {
        let cartridge = Cartridge::open(rom, expected)?;
        let (startup, original) = cartridge.load()?;
        let chart = Chart::open(map, &original)?;
        let symbols = Symbols::open(tree, &chart)?;
        Ok(Self {
            cartridge,
            startup,
            original,
            chart,
            symbols,
        })
    }

    fn publish(
        &self,
        (out, listing): (&Path, &Path),
        mut memory: Memory,
        installed: &[Installed],
    ) -> Result<(String, usize), LinkError> {
        self.startup.retarget(&mut memory)?;
        let changes: Changes = self.cartridge.changes(&self.startup, &memory)?;
        let mut staged = Staged::new(out)?;
        let built = self.cartridge.store(&changes, &mut staged)?;
        let writes = memory.changes_from(&self.original);
        let text = description(self.cartridge.digest(), &built, installed, &writes);
        write_text(listing, &text)?;
        staged.publish()?;
        Ok((built, writes.len()))
    }
}

fn listing_beside(rom: &Path, out: &Path) -> Result<PathBuf, LinkError> {
    let listing = out.with_extension("json");
    if listing == out {
        return Err(LinkError::refused("the ROM and its listing need two names"));
    }
    require_other_file(rom, out)?;
    require_other_file(rom, &listing)?;
    if fs::exists(&listing).map_err(LinkError::at(&listing))? {
        let mut opening = Vec::new();
        File::open(&listing)
            .and_then(|file| file.take(OPENING.len() as u64).read_to_end(&mut opening))
            .map_err(LinkError::at(&listing))?;
        if opening != OPENING {
            let reason = format!("{} is not the listing of a ROM", listing.display());
            return Err(LinkError::refused(reason));
        }
    }
    Ok(listing)
}

fn hybrid(paths: &Paths, expected: &str) -> Result<Report, LinkError> {
    let listing = listing_beside(&paths.rom, &paths.out)?;
    let bench = Bench::open(&paths.rom, &paths.tree, &paths.map, expected)?;
    let objects = object::open(&paths.tree, &bench.symbols, &bench.chart)?;
    let mut memory = bench.original.clone();
    let outcome = {
        let workshop = Workshop::beside(&paths.out)?;
        let (chart, symbols) = (&bench.chart, &bench.symbols);
        hybrid::build(&mut memory, chart, symbols, &objects, &workshop)?
    };
    let (built, writes) = bench.publish((&paths.out, &listing), memory, &outcome.installed)?;
    Ok(Report::new("OK", "hybrid")
        .text("rom", bench.cartridge.digest())
        .text("built", built)
        .count("functions", outcome.installed.len())
        .names("common", outcome.common)
        .names("doubtful", outcome.doubtful)
        .count("compiled", outcome.compiled)
        .count("freed", outcome.freed)
        .count("overflow", outcome.overflow)
        .names("fast_constants", outcome.fast_constants)
        .count("writes", writes))
}
