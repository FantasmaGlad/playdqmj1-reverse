use std::collections::BTreeMap;

use super::elf::{Object, half, text, word};

const VERSION: u16 = 5;
const COMPILE_UNIT: u8 = 1;
const POINTER_BYTES: u8 = 4;
const MAX_DEPTH: usize = 64;

pub const NAME: u16 = 0x03;
pub const LOW_ADDRESS: u16 = 0x11;
pub const EXTERNAL: u16 = 0x3F;
pub const BYTE_SIZE: u16 = 0x0B;
pub const UPPER_BOUND: u16 = 0x2F;
pub const COUNT: u16 = 0x37;
pub const MEMBER_OFFSET: u16 = 0x38;
pub const ENCODING: u16 = 0x3E;
pub const TYPE: u16 = 0x49;
pub const BIT_SIZE: u16 = 0x0D;
pub const BIT_OFFSET: u16 = 0x6B;
pub const ORIGIN: u16 = 0x31;
pub const SPECIFICATION: u16 = 0x47;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Field {
    Number(u64),
    Text(String),
    Entry(usize),
    Opaque,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Entry {
    pub tag: u16,
    pub fields: BTreeMap<u16, Field>,
    pub children: Vec<usize>,
}

impl Entry {
    pub fn number(&self, name: u16) -> Option<u64> {
        match self.fields.get(&name)? {
            Field::Number(number) => Some(*number),
            _ => None,
        }
    }

    pub fn entry(&self, name: u16) -> Option<usize> {
        match self.fields.get(&name)? {
            Field::Entry(entry) => Some(*entry),
            _ => None,
        }
    }

    pub fn text(&self, name: u16) -> Option<&str> {
        match self.fields.get(&name)? {
            Field::Text(text) => Some(text),
            _ => None,
        }
    }
}

pub type Entries = BTreeMap<usize, Entry>;

struct Shape {
    tag: u16,
    has_children: bool,
    fields: Vec<(u16, u16, u64)>,
}

struct Cursor<'a> {
    bytes: &'a [u8],
    at: usize,
}

impl Cursor<'_> {
    fn byte(&mut self) -> Option<u8> {
        let byte = *self.bytes.get(self.at)?;
        self.at += 1;
        Some(byte)
    }

    fn skip(&mut self, count: usize) -> Option<()> {
        self.at = self.at.checked_add(count)?;
        (self.at <= self.bytes.len()).then_some(())
    }

    fn variable(&mut self) -> Option<(u64, u32, bool)> {
        let (mut value, mut shift) = (0_u64, 0);
        loop {
            let byte = self.byte()?;
            if shift < u64::BITS {
                value |= u64::from(byte & 0x7F) << shift;
            }
            shift += 7;
            if byte & 0x80 == 0 {
                return Some((value, shift, byte & 0x40 != 0));
            }
            if shift > u64::BITS {
                return None;
            }
        }
    }

    fn unsigned(&mut self) -> Option<u64> {
        Some(self.variable()?.0)
    }

    fn signed(&mut self) -> Option<u64> {
        let (value, shift, negative) = self.variable()?;
        let sign = if negative && shift < u64::BITS {
            u64::MAX << shift
        } else {
            0
        };
        Some(value | sign)
    }

    fn fixed(&mut self, size: usize) -> Option<u64> {
        let start = self.at;
        self.skip(size)?;
        let bytes = self.bytes.get(start..self.at)?;
        let bytes = bytes.iter().rev().take(8);
        Some(bytes.fold(0, |value, byte| value << 8 | u64::from(*byte)))
    }

    fn short(&mut self) -> Option<u16> {
        u16::try_from(self.unsigned()?).ok()
    }
}

fn shapes(bytes: &[u8], start: usize) -> Option<BTreeMap<u64, Shape>> {
    let mut cursor = Cursor { bytes, at: start };
    let mut found = BTreeMap::new();
    loop {
        let code = cursor.unsigned()?;
        if code == 0 {
            return Some(found);
        }
        let tag = cursor.short()?;
        let has_children = cursor.byte()? != 0;
        let mut fields = Vec::new();
        loop {
            let (name, form) = (cursor.short()?, cursor.short()?);
            let implied = if form == 0x21 { cursor.signed()? } else { 0 };
            if (name, form) == (0, 0) {
                break;
            }
            fields.push((name, form, implied));
        }
        let shape = Shape {
            tag,
            has_children,
            fields,
        };
        found.insert(code, shape);
    }
}

const fn size_of(form: u16) -> usize {
    match form {
        0x0B | 0x0C | 0x11 => 1,
        0x05 | 0x12 => 2,
        0x01 | 0x06 | 0x0E | 0x10 | 0x13 | 0x17 | 0x1F => 4,
        0x07 | 0x14 | 0x20 => 8,
        0x1E => 16,
        _ => 0,
    }
}

fn field(
    cursor: &mut Cursor<'_>,
    object: &Object<'_>,
    unit: usize,
    form: u16,
    implied: u64,
) -> Option<Field> {
    let size = size_of(form);
    let known = match form {
        0x08 => {
            let found = text(cursor.bytes, cursor.at)?;
            cursor.skip(found.len() + 1)?;
            Field::Text(found.to_owned())
        }
        0x0E | 0x1F => {
            let strings = if form == 0x0E {
                object.strings
            } else {
                object.line_strings
            };
            let offset = usize::try_from(cursor.fixed(size)?).ok()?;
            Field::Text(text(strings, offset)?.to_owned())
        }
        0x11..=0x14 => Field::Entry(unit.checked_add(usize::try_from(cursor.fixed(size)?).ok()?)?),
        0x15 => Field::Entry(unit.checked_add(usize::try_from(cursor.unsigned()?).ok()?)?),
        0x10 => Field::Entry(usize::try_from(cursor.fixed(size)?).ok()?),
        0x0D => Field::Number(cursor.signed()?),
        0x0F => Field::Number(cursor.unsigned()?),
        0x19 => Field::Number(1),
        0x21 => Field::Number(implied),
        0x01 | 0x05 | 0x06 | 0x07 | 0x0B | 0x0C | 0x17 | 0x1E | 0x20 => {
            Field::Number(cursor.fixed(size)?)
        }
        0x03 | 0x04 | 0x09 | 0x0A | 0x18 => {
            let length = match form {
                0x03 => cursor.fixed(2)?,
                0x04 => cursor.fixed(4)?,
                0x0A => cursor.fixed(1)?,
                _ => cursor.unsigned()?,
            };
            cursor.skip(usize::try_from(length).ok()?)?;
            Field::Opaque
        }
        _ => return None,
    };
    Some(known)
}

pub fn entries(object: &Object<'_>) -> Option<Entries> {
    let mut found = Entries::new();
    let mut unit = 0;
    while unit < object.info.len() {
        let length = word(object.info, unit)? as usize;
        let end = unit.checked_add(4)?.checked_add(length)?;
        let bytes = object.info.get(..end)?;
        let supported = half(bytes, unit + 4)? == VERSION
            && *bytes.get(unit + 6)? == COMPILE_UNIT
            && *bytes.get(unit + 7)? == POINTER_BYTES;
        if !supported {
            return None;
        }
        let shapes = shapes(object.abbreviations, word(bytes, unit + 8)? as usize)?;
        read_unit(object, &shapes, unit, bytes, &mut found)?;
        unit = end;
    }
    Some(found)
}

fn read_unit(
    object: &Object<'_>,
    shapes: &BTreeMap<u64, Shape>,
    unit: usize,
    bytes: &[u8],
    found: &mut Entries,
) -> Option<()> {
    let mut cursor = Cursor {
        bytes,
        at: unit + 12,
    };
    let mut parents: Vec<usize> = Vec::new();
    while cursor.at < bytes.len() {
        let at = cursor.at;
        let code = cursor.unsigned()?;
        if code == 0 {
            parents.pop();
            continue;
        }
        let shape = shapes.get(&code)?;
        let mut entry = Entry {
            tag: shape.tag,
            ..Entry::default()
        };
        for &(name, form, implied) in &shape.fields {
            let field = field(&mut cursor, object, unit, form, implied)?;
            entry.fields.insert(name, field);
        }
        if let Some(parent) = parents.last().and_then(|parent| found.get_mut(parent)) {
            parent.children.push(at);
        }
        found.insert(at, entry);
        if shape.has_children {
            parents.push(at);
        }
        if parents.len() > MAX_DEPTH {
            return None;
        }
    }
    Some(())
}
