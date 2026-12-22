use std::collections::BTreeMap;
use std::error::Error;
use std::fs;
use std::path::{Path, PathBuf};

use playdqmj1_core::nds::nds_crc16;

pub type TestResult<T = ()> = Result<T, Box<dyn Error>>;

const ARM9_OFFSET: usize = 0x4000;
pub const ARM9_RAM: u32 = 0x0200_0000;
const FPK_NAME_BYTES: usize = 32;

pub struct RomBuilder {
    pub game_code: [u8; 4],
    pub arm9: Vec<u8>,
    pub files: Vec<(String, Vec<u8>)>,
}

impl RomBuilder {
    pub fn new() -> Self {
        Self {
            game_code: *b"AJRP",
            arm9: b"arm9 code".to_vec(),
            files: vec![("t.bin".to_owned(), b"TEST".to_vec())],
        }
    }

    pub fn file(mut self, name: &str, data: &[u8]) -> Self {
        self.files.push((name.to_owned(), data.to_vec()));
        self
    }

    pub fn build(&self) -> TestResult<Vec<u8>> {
        let mut rom = vec![0; ARM9_OFFSET];
        rom[..9].copy_from_slice(b"DQM:JOKER");
        rom[0x0C..0x10].copy_from_slice(&self.game_code);
        rom[0x10..0x12].copy_from_slice(b"GD");
        put_section(&mut rom, 0x20, &self.arm9)?;
        rom[0x28..0x2C].copy_from_slice(&ARM9_RAM.to_le_bytes());
        put_section(&mut rom, 0x30, b"arm7 code")?;
        put_section(&mut rom, 0x40, &self.name_table()?)?;
        let mut allocations = Vec::new();
        for (_, data) in &self.files {
            allocations.extend(u32::try_from(rom.len())?.to_le_bytes());
            rom.extend_from_slice(data);
            allocations.extend(u32::try_from(rom.len())?.to_le_bytes());
        }
        put_section(&mut rom, 0x48, &allocations)?;
        let logo = nds_crc16(&rom[0x0C0..0x15C]);
        rom[0x15C..0x15E].copy_from_slice(&logo.to_le_bytes());
        let header = nds_crc16(&rom[..0x15E]);
        rom[0x15E..0x160].copy_from_slice(&header.to_le_bytes());
        Ok(rom)
    }

    fn name_table(&self) -> TestResult<Vec<u8>> {
        let mut table = vec![8, 0, 0, 0, 0, 0, 1, 0];
        for (name, _) in &self.files {
            table.push(u8::try_from(name.len())?);
            table.extend(name.bytes());
        }
        table.push(0);
        Ok(table)
    }
}

fn put_section(rom: &mut Vec<u8>, field: usize, data: &[u8]) -> TestResult {
    let offset = u32::try_from(rom.len())?;
    let size = u32::try_from(data.len())?;
    let size_field = if field < 0x40 { field + 12 } else { field + 4 };
    rom[field..field + 4].copy_from_slice(&offset.to_le_bytes());
    rom[size_field..size_field + 4].copy_from_slice(&size.to_le_bytes());
    rom.extend_from_slice(data);
    Ok(())
}

pub fn fpk(entries: &[(&str, &[u8])]) -> TestResult<Vec<u8>> {
    let mut table = b"FPK\0".to_vec();
    table.extend(u32::try_from(entries.len())?.to_le_bytes());
    let mut offset = table.len() + entries.len() * (FPK_NAME_BYTES + 8);
    let mut payload = Vec::new();
    for (name, data) in entries {
        let mut field = [0; FPK_NAME_BYTES];
        field[..name.len()].copy_from_slice(name.as_bytes());
        table.extend(field);
        table.extend(u32::try_from(offset)?.to_le_bytes());
        table.extend(u32::try_from(data.len())?.to_le_bytes());
        offset += data.len();
        payload.extend_from_slice(data);
    }
    table.extend(payload);
    Ok(table)
}

pub struct Scratch(PathBuf);

impl Scratch {
    pub fn new(test: &str) -> TestResult<Self> {
        let name = format!("dqmj1-extract-{test}-{}", std::process::id());
        let path = std::env::temp_dir().join(name);
        fs::create_dir(&path)?;
        Ok(Self(path))
    }

    pub fn join(&self, name: &str) -> PathBuf {
        self.0.join(name)
    }

    pub fn is_empty(&self) -> TestResult<bool> {
        Ok(fs::read_dir(&self.0)?.next().is_none())
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        if let Err(err) = fs::remove_dir_all(&self.0) {
            eprintln!("{} left behind: {err}", self.0.display());
        }
    }
}

pub fn read_tree(root: &Path) -> TestResult<BTreeMap<PathBuf, Vec<u8>>> {
    let mut tree = BTreeMap::new();
    let mut directories = vec![root.to_path_buf()];
    while let Some(directory) = directories.pop() {
        for entry in fs::read_dir(directory)? {
            let path = entry?.path();
            if path.is_dir() {
                directories.push(path);
            } else {
                let data = fs::read(&path)?;
                tree.insert(path.strip_prefix(root)?.to_path_buf(), data);
            }
        }
    }
    Ok(tree)
}
