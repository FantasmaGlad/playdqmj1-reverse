const MAGIC: [u8; 7] = [0x7F, b'E', b'L', b'F', 1, 1, 1];
const RELOCATABLE: u16 = 1;
const ARM: u16 = 40;
const SECTION_BYTES: usize = 40;
const RELOCATIONS_WITH_ADDENDS: u32 = 4;
const COMPRESSED: u32 = 0x800;

#[derive(Debug, Clone, Copy)]
pub struct Object<'a> {
    pub info: &'a [u8],
    pub abbreviations: &'a [u8],
    pub strings: &'a [u8],
    pub line_strings: &'a [u8],
}

pub fn half(bytes: &[u8], offset: usize) -> Option<u16> {
    let bytes = bytes.get(offset..)?.first_chunk()?;
    Some(u16::from_le_bytes(*bytes))
}

pub fn word(bytes: &[u8], offset: usize) -> Option<u32> {
    let bytes = bytes.get(offset..)?.first_chunk()?;
    Some(u32::from_le_bytes(*bytes))
}

pub fn text(bytes: &[u8], offset: usize) -> Option<&str> {
    let rest = bytes.get(offset..)?;
    let end = rest.iter().position(|byte| *byte == 0)?;
    str::from_utf8(rest.get(..end)?).ok()
}

#[derive(Debug, Clone, Copy)]
struct Section<'a> {
    name: &'a str,
    kind: u32,
    flags: u32,
    bytes: &'a [u8],
}

fn sections(file: &[u8]) -> Option<Vec<Section<'_>>> {
    let table = word(file, 0x20)? as usize;
    let (count, names) = (half(file, 0x30)?, half(file, 0x32)?);
    let header = |index: usize| {
        let start = table.checked_add(index * SECTION_BYTES)?;
        file.get(start..start.checked_add(SECTION_BYTES)?)
    };
    let content = |header: &[u8]| {
        let (start, size) = (word(header, 16)? as usize, word(header, 20)? as usize);
        file.get(start..start.checked_add(size)?)
    };
    let names = content(header(names.into())?)?;
    let found = (0..usize::from(count)).map(|index| {
        let header = header(index)?;
        let kind = word(header, 4)?;
        let empty = matches!(kind, 0 | 8);
        Some(Section {
            name: text(names, word(header, 0)? as usize)?,
            kind,
            flags: word(header, 8)?,
            bytes: if empty { &[] } else { content(header)? },
        })
    });
    found.collect()
}

pub fn read(file: &[u8]) -> Result<Object<'_>, &'static str> {
    let is_object = file.starts_with(&MAGIC)
        && half(file, 16) == Some(RELOCATABLE)
        && half(file, 18) == Some(ARM);
    if !is_object {
        return Err("is not an object of the ARM");
    }
    let sections = sections(file).ok_or("has a broken section")?;
    let find = |name: &str| {
        let found = sections.iter().find(|section| section.name == name);
        found.map_or(&[][..], |section| section.bytes)
    };
    let debug = |section: &&Section<'_>| section.name.starts_with(".debug_");
    if sections
        .iter()
        .filter(debug)
        .any(|section| section.flags & COMPRESSED != 0)
    {
        return Err("has compressed debug information");
    }
    let moved = |section: &Section<'_>| {
        section.kind == RELOCATIONS_WITH_ADDENDS && section.name.ends_with(".debug_info")
    };
    if sections.iter().any(moved) {
        return Err("keeps the values of its debug information outside of it");
    }
    let info = find(".debug_info");
    if info.is_empty() {
        return Err("has no debug information, compile it with -g");
    }
    Ok(Object {
        info,
        abbreviations: find(".debug_abbrev"),
        strings: find(".debug_str"),
        line_strings: find(".debug_line_str"),
    })
}
