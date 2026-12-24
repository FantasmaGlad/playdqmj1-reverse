use std::fmt;

const MAGIC: [u8; 7] = [0x7F, b'E', b'L', b'F', 1, 1, 1];
const HEADER_BYTES: usize = 52;
const SECTION_BYTES: usize = 40;
const SYMBOL_BYTES: usize = 16;
const RELOCATION_BYTES: usize = 8;
const ARM: u16 = 40;
const RESERVED_SECTIONS: u16 = 0xFF00;
const ABSOLUTE: u16 = 0xFFF1;
const FUNCTION: u8 = 2;
const SECTION_HEADERS: usize = 0x20;
pub const FLAGS_IN_SECTION: usize = 8;

pub const PROGRAM_BITS: u32 = 1;
const SYMBOL_TABLE: u32 = 2;
const STRING_TABLE: u32 = 3;
const RELOCATIONS_WITH_ADDEND: u32 = 4;
pub const NO_BITS: u32 = 8;
const RELOCATIONS: u32 = 9;

pub const WRITABLE: u32 = 1;
pub const ALLOCATED: u32 = 2;
pub const MERGED: u32 = 0x10 | 0x20;
pub const GROUPED: u32 = 0x200;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Relocatable,
    Executable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Home {
    Undefined,
    Absolute,
    Section(usize),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Binding {
    Local,
    Global,
    Weak,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Symbol {
    pub name: String,
    pub value: u32,
    pub size: u32,
    pub binding: Binding,
    pub is_function: bool,
    pub home: Home,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Relocation {
    pub offset: u32,
    pub symbol: usize,
    pub kind: u8,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Section {
    pub name: String,
    pub kind: u32,
    pub flags: u32,
    pub address: u32,
    pub size: u32,
    pub align: u32,
    pub bytes: Vec<u8>,
    pub relocations: Vec<Relocation>,
    pub header: usize,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Elf {
    pub kind: Kind,
    pub sections: Vec<Section>,
    pub symbols: Vec<Symbol>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ElfError(String);

impl fmt::Display for ElfError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for ElfError {}

fn broken(reason: impl Into<String>) -> ElfError {
    ElfError(reason.into())
}

fn slice(bytes: &[u8], start: usize, size: usize) -> Option<&[u8]> {
    bytes.get(start..start.checked_add(size)?)
}

fn half(bytes: &[u8], offset: usize) -> Option<u16> {
    Some(u16::from_le_bytes(*bytes.get(offset..)?.first_chunk()?))
}

fn word(bytes: &[u8], offset: usize) -> Option<u32> {
    Some(u32::from_le_bytes(*bytes.get(offset..)?.first_chunk()?))
}

fn name(table: &[u8], offset: u32) -> Option<String> {
    let rest = table.get(offset as usize..)?;
    let end = rest.iter().position(|byte| *byte == 0)?;
    let text = str::from_utf8(rest.get(..end)?).ok()?;
    text.is_ascii().then(|| text.to_owned())
}

struct RawSection<'a> {
    name: u32,
    kind: u32,
    link: u32,
    info: u32,
    entry: u32,
    contents: &'a [u8],
    section: Section,
}

pub fn read(bytes: &[u8]) -> Result<Elf, ElfError> {
    let header = slice(bytes, 0, HEADER_BYTES).ok_or_else(|| broken("the header is cut"))?;
    if !header.starts_with(&MAGIC) || half(header, 0x12) != Some(ARM) {
        return Err(broken("not a 32-bit little-endian ARM file"));
    }
    let kind = match half(header, 0x10) {
        Some(1) => Kind::Relocatable,
        Some(2) => Kind::Executable,
        _ => return Err(broken("neither an object nor a program")),
    };
    let raw = raw_sections(bytes, header)?;
    let symbols = symbols(&raw)?;
    let mut sections = Vec::with_capacity(raw.len());
    for raw in &raw {
        sections.push(raw.section.clone());
    }
    for (index, raw) in raw.iter().enumerate() {
        match raw.kind {
            RELOCATIONS => attach(raw, symbols.as_ref(), &mut sections)?,
            RELOCATIONS_WITH_ADDEND => {
                return Err(broken(format!("section {index} holds explicit addends")));
            }
            _ => {}
        }
    }
    let symbols = symbols.unwrap_or_default();
    Ok(Elf {
        kind,
        sections,
        symbols,
    })
}

fn raw_sections<'a>(bytes: &'a [u8], header: &[u8]) -> Result<Vec<RawSection<'a>>, ElfError> {
    let cut = || broken("the section table is cut");
    let start = word(header, SECTION_HEADERS).ok_or_else(cut)? as usize;
    let count = half(header, 0x30).filter(|count| *count < RESERVED_SECTIONS);
    let count = usize::from(count.ok_or_else(cut)?);
    if count == 0 || half(header, 0x2E).map(usize::from) != Some(SECTION_BYTES) {
        return Err(broken("the section table is not readable"));
    }
    let table = slice(bytes, start, count * SECTION_BYTES).ok_or_else(cut)?;
    let mut sections = Vec::with_capacity(count);
    for (index, entry) in table.as_chunks::<SECTION_BYTES>().0.iter().enumerate() {
        let outside = || broken(format!("section {index} is outside the file"));
        let at = start + index * SECTION_BYTES;
        sections.push(raw_section(bytes, entry, at).ok_or_else(outside)?);
    }
    let names = half(header, 0x32).map(usize::from);
    let names = names.and_then(|index| sections.get(index));
    let names = names
        .filter(|names| names.kind == STRING_TABLE)
        .map(|names| names.contents);
    let names = names.ok_or_else(|| broken("the section names are missing"))?;
    for (index, raw) in sections.iter_mut().enumerate() {
        let unnamed = || broken(format!("section {index} has no readable name"));
        raw.section.name = name(names, raw.name).ok_or_else(unnamed)?;
    }
    Ok(sections)
}

fn raw_section<'a>(bytes: &'a [u8], entry: &[u8], header: usize) -> Option<RawSection<'a>> {
    let kind = word(entry, 4)?;
    let (start, size) = (word(entry, 0x10)?, word(entry, 0x14)?);
    let contents = match kind {
        0 | NO_BITS => &[],
        _ => slice(bytes, start as usize, size as usize)?,
    };
    let align = word(entry, 0x20)?.max(1);
    let section = Section {
        name: String::new(),
        kind,
        flags: word(entry, FLAGS_IN_SECTION)?,
        address: word(entry, 0xC)?,
        size,
        align: align.is_power_of_two().then_some(align)?,
        bytes: contents.to_vec(),
        relocations: Vec::new(),
        header,
    };
    Some(RawSection {
        name: word(entry, 0)?,
        kind,
        link: word(entry, 0x18)?,
        info: word(entry, 0x1C)?,
        entry: word(entry, 0x24)?,
        contents,
        section,
    })
}

fn symbols(sections: &[RawSection<'_>]) -> Result<Option<Vec<Symbol>>, ElfError> {
    let mut tables = sections
        .iter()
        .filter(|section| section.kind == SYMBOL_TABLE);
    let Some(table) = tables.next() else {
        return Ok(None);
    };
    let whole =
        table.contents.len().is_multiple_of(SYMBOL_BYTES) && table.entry as usize == SYMBOL_BYTES;
    if tables.next().is_some() || !whole {
        return Err(broken("the symbol table is not readable"));
    }
    let names = sections.get(table.link as usize);
    let names = names
        .filter(|names| names.kind == STRING_TABLE)
        .map(|names| names.contents);
    let names = names.ok_or_else(|| broken("the symbol names are missing"))?;
    let entries = table
        .contents
        .as_chunks::<SYMBOL_BYTES>()
        .0
        .iter()
        .enumerate();
    let found = entries.map(|(index, entry)| {
        let unreadable = || broken(format!("symbol {index} is not readable"));
        symbol(entry, names, sections).ok_or_else(unreadable)
    });
    found.collect::<Result<Vec<_>, _>>().map(Some)
}

fn symbol(entry: &[u8], names: &[u8], sections: &[RawSection<'_>]) -> Option<Symbol> {
    let (value, size) = (word(entry, 4)?, word(entry, 8)?);
    let information = *entry.get(12)?;
    let binding = match information >> 4 {
        0 => Binding::Local,
        1 => Binding::Global,
        2 => Binding::Weak,
        _ => return None,
    };
    let home = match half(entry, 14)? {
        0 => Home::Undefined,
        ABSOLUTE => Home::Absolute,
        index if index < RESERVED_SECTIONS => {
            sections.get(usize::from(index))?;
            Home::Section(usize::from(index))
        }
        _ => return None,
    };
    Some(Symbol {
        name: name(names, word(entry, 0)?)?,
        value,
        size,
        binding,
        is_function: information & 0xF == FUNCTION,
        home,
    })
}

fn attach(
    raw: &RawSection<'_>,
    symbols: Option<&Vec<Symbol>>,
    sections: &mut [Section],
) -> Result<(), ElfError> {
    let owner = &raw.section.name;
    let known = symbols.map_or(0, Vec::len);
    let whole = raw.contents.len().is_multiple_of(RELOCATION_BYTES)
        && raw.entry as usize == RELOCATION_BYTES;
    let target = sections.get_mut(raw.info as usize).filter(|_| whole);
    let target = target.ok_or_else(|| broken(format!("{owner} is not readable")))?;
    for (index, entry) in raw
        .contents
        .as_chunks::<RELOCATION_BYTES>()
        .0
        .iter()
        .enumerate()
    {
        let relocation = word(entry, 0)
            .zip(word(entry, 4))
            .map(|(offset, information)| Relocation {
                offset,
                symbol: (information >> 8) as usize,
                kind: information.to_le_bytes()[0],
            });
        let inside = relocation.filter(|found| {
            let end = found.offset.checked_add(4);
            end.is_some_and(|end| end <= target.size) && found.symbol < known
        });
        let outside = || broken(format!("{owner} entry {index} is outside its section"));
        target.relocations.push(inside.ok_or_else(outside)?);
    }
    Ok(())
}
