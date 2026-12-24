mod parts;
mod startup;
mod store;

use std::fmt::Write;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

use dqmj1_extract::rom::MAX_ROM_BYTES;
use dqmj1_map::image::Module;
use playdqmj1_core::nds::digest::RomHasher;
use playdqmj1_core::nds::{HEADER_READ_LEN, Header, RomIndex, RomLayout, RomTables, TableRange};

use crate::LinkError;
use crate::memory::{Memory, Region};
use parts::{Content, Part, parts, positions};
pub use startup::Startup;
pub use store::Changes;

pub const EUROPEAN_ROM: &str = "9c6295eb95cdb72618dae45019b3aa02aa926f74368b2f79eaaa0d6e728368a7";
const MAX_PART_BYTES: u32 = 16 * 1024 * 1024;
const CHUNK_BYTES: usize = 64 * 1024;
const FOOTER_BYTES: u32 = 12;
const CALLBACK: u32 = 0x70;
const FOOTER_MARK: [u8; 4] = 0xDEC0_0621_u32.to_le_bytes();

#[derive(Debug)]
pub struct Cartridge {
    path: PathBuf,
    file: File,
    size: u32,
    digest: String,
    index: RomIndex,
    parts: Vec<Part>,
}

impl Cartridge {
    pub fn open(path: &Path, expected: &str) -> Result<Self, LinkError> {
        let file = File::open(path).map_err(LinkError::at(path))?;
        let size = file.metadata().map_err(LinkError::at(path))?.len();
        let size = u32::try_from(size)
            .ok()
            .filter(|size| u64::from(*size) <= MAX_ROM_BYTES);
        let size = size.ok_or_else(|| LinkError::refused("this file is too large for a ROM"))?;
        let source = Source {
            path,
            file: &file,
            size,
        };
        let digest = source.digest()?;
        if digest != expected {
            return Err(LinkError::OtherRom {
                expected: expected.to_owned(),
                found: digest,
            });
        }
        let header = u32::try_from(HEADER_READ_LEN).unwrap_or(u32::MAX);
        let header = Header::parse(&source.read(0, header)?)?;
        let index = read_index(&source, &header)?;
        let end = u64::from(header.arm9.rom_offset) + u64::from(header.arm9.size);
        let footer = u32::try_from(end)
            .ok()
            .map(|end| source.read(end, FOOTER_BYTES));
        let marked = footer
            .transpose()?
            .is_some_and(|footer| footer.starts_with(&FOOTER_MARK));
        if !marked {
            return Err(LinkError::refused("the program of the ARM9 has no footer"));
        }
        let parts = parts(&header, index.nitro().fat())?;
        if !positions(&parts, |part| part.size)?
            .eq(&parts.iter().map(|part| part.start).collect::<Vec<_>>())
        {
            return Err(LinkError::refused(
                "the parts of the ROM do not follow each other",
            ));
        }
        Ok(Self {
            path: path.to_path_buf(),
            file,
            size,
            digest,
            index,
            parts,
        })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn digest(&self) -> &str {
        &self.digest
    }

    fn source(&self) -> Source<'_> {
        Source {
            path: &self.path,
            file: &self.file,
            size: self.size,
        }
    }

    pub fn load(&self) -> Result<(Startup, Memory), LinkError> {
        let program = self.index.header().arm9;
        let bytes = self
            .source()
            .read(program.rom_offset, program.size + FOOTER_BYTES)?;
        let (startup, mut memory) = Startup::read(program.ram_address, program.size, &bytes)?;
        for overlay in self.index.arm9_overlays() {
            let unreadable = || LinkError::refused(format!("overlay {} is unreadable", overlay.id));
            let module = Module::overlay(overlay.id).ok_or_else(unreadable)?;
            let file = self.index.file_range(overlay.file_id as usize)?;
            if overlay.is_compressed() || file.len() != overlay.ram_size as usize {
                return Err(unreadable());
            }
            let region = Region {
                address: overlay.ram_address,
                bytes: self.source().read(file.start, overlay.ram_size)?,
                zeroed: overlay.bss_size,
            };
            memory.insert(module, region)?;
        }
        let callback = self.source().read(CALLBACK, 4)?;
        let callback = callback.first_chunk().map(|word| u32::from_le_bytes(*word));
        memory.name_entries(
            [Some(program.entry_address), callback]
                .into_iter()
                .flatten()
                .collect(),
        );
        Ok((startup, memory))
    }

    pub fn changes(&self, startup: &Startup, memory: &Memory) -> Result<Changes, LinkError> {
        let (program, program_size) = startup.assemble(memory)?;
        let base = self.index.header().arm9.ram_address;
        let (_, read) = Startup::read(base, program_size, &program)?;
        if read
            .modules()
            .any(|module| read.region(module) != memory.region(module))
        {
            let reason = "the program of the ARM9 would start with another memory";
            return Err(LinkError::refused(reason));
        }
        let mut changes = Changes::of_program(program, program_size);
        for overlay in self.index.arm9_overlays() {
            let module = Module::overlay(overlay.id);
            let region = module.and_then(|module| memory.region(module));
            let region = region.ok_or_else(|| LinkError::refused("an overlay is missing"))?;
            if region.size() != overlay.ram_size {
                let reason = format!("overlay {} changes its size", overlay.id);
                return Err(LinkError::refused(reason));
            }
            changes.replace_file(overlay.file_id as usize, region.bytes.clone());
        }
        Ok(changes)
    }
}

#[derive(Debug, Clone, Copy)]
struct Source<'a> {
    path: &'a Path,
    file: &'a File,
    size: u32,
}

impl Source<'_> {
    fn digest(&self) -> Result<String, LinkError> {
        let mut file = self.file;
        file.seek(SeekFrom::Start(0))
            .map_err(LinkError::at(self.path))?;
        let mut hasher = RomHasher::new();
        let mut chunk = vec![0; CHUNK_BYTES];
        let mut size = 0;
        loop {
            let read = file.read(&mut chunk).map_err(LinkError::at(self.path))?;
            if read == 0 {
                return Ok(hexadecimal(&hasher.finalize()));
            }
            size += read;
            if size > self.size as usize {
                let reason = format!("{} is longer than its announced size", self.path.display());
                return Err(LinkError::refused(reason));
            }
            hasher.update(chunk.get(..read).unwrap_or_default());
        }
    }

    fn read(&self, start: u32, size: u32) -> Result<Vec<u8>, LinkError> {
        let end = start.checked_add(size).filter(|end| *end <= self.size);
        if end.is_none() || size > MAX_PART_BYTES {
            let reason = format!("{start:#x} and its {size} bytes are outside the ROM");
            return Err(LinkError::refused(reason));
        }
        let mut bytes = vec![0; size as usize];
        let mut file = self.file;
        file.seek(SeekFrom::Start(start.into()))
            .and_then(|_| file.read_exact(&mut bytes))
            .map_err(LinkError::at(self.path))?;
        Ok(bytes)
    }
}

fn read_index(source: &Source<'_>, header: &Header) -> Result<RomIndex, LinkError> {
    let layout = RomLayout::of(header);
    let table = |range: TableRange| match range.size {
        0 => Ok(Vec::new()),
        size => source.read(range.offset, size),
    };
    let (fnt, fat) = (table(layout.fnt)?, table(layout.fat)?);
    let (arm9, arm7) = (table(layout.arm9_overlay)?, table(layout.arm7_overlay)?);
    let tables = RomTables {
        fnt: &fnt,
        fat: &fat,
        arm9_overlay: &arm9,
        arm7_overlay: &arm7,
    };
    Ok(RomIndex::from_tables(
        header.clone(),
        &tables,
        source.size as usize,
    )?)
}

pub fn hexadecimal(bytes: &[u8]) -> String {
    bytes.iter().fold(String::new(), |mut text, byte| {
        let _ = write!(text, "{byte:02x}");
        text
    })
}
