use std::fmt::Write;
use std::path::{Path, PathBuf};

use dqmj1_map::files::read_text;
use dqmj1_map::image::Module;

use crate::LinkError;
use crate::chart::Chart;
use crate::memory::Memory;
use crate::symbols::{MODULES, Symbols, region_directory};

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Data {
    pub text: String,
    pub lines: usize,
    pub bytes: u64,
    pub pointers: usize,
}

pub fn data_path(tree: &Path) -> PathBuf {
    region_directory(tree).join("data.txt")
}

pub fn describe(memory: &Memory, chart: &Chart, symbols: &Symbols) -> Data {
    let mut data = Data::default();
    for module in MODULES {
        for span in chart.data(module) {
            let mut cuts = vec![span.address];
            cuts.extend(symbols.inside(module, span.address + 1, span.end()));
            cuts.push(span.end());
            for [start, end] in cuts.array_windows() {
                data.line(memory, chart, symbols, module, (*start, *end));
            }
        }
    }
    data
}

impl Data {
    fn line(
        &mut self,
        memory: &Memory,
        chart: &Chart,
        symbols: &Symbols,
        module: Module,
        (start, end): (u32, u32),
    ) {
        let size = end - start;
        let name = symbols.name_of((module, start));
        let _ = write!(self.text, "{module} {start:#010x} {size} {name}");
        let image = memory.image(module);
        let words = image.iter().flat_map(|image| image.words(start, end));
        let mut separator = " pointers :";
        for (address, value) in words {
            if chart.starting_at(module, value).next().is_some() {
                let _ = write!(self.text, "{separator} {:#x}", address - start);
                self.pointers += 1;
                separator = "";
            }
        }
        self.text.push('\n');
        self.lines += 1;
        self.bytes += u64::from(size);
    }
}

pub fn require_current(tree: &Path, expected: &Data) -> Result<(), LinkError> {
    let path = data_path(tree);
    let stale = |line: usize| {
        let path = path.display();
        LinkError::refused(format!(
            "{path}:{line}: differs from the ROM, write it again with data"
        ))
    };
    let written = read_text(&path)?;
    if written == expected.text {
        return Ok(());
    }
    let same = written.split('\n').zip(expected.text.split('\n'));
    Err(stale(
        1 + same.take_while(|(left, right)| left == right).count(),
    ))
}
