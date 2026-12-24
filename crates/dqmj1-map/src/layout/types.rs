use std::cell::Cell;
use std::collections::{BTreeMap, BTreeSet};

use super::entries::{
    BIT_OFFSET, BIT_SIZE, BYTE_SIZE, COUNT, ENCODING, EXTERNAL, Entries, Entry, LOW_ADDRESS,
    MEMBER_OFFSET, NAME, ORIGIN, SPECIFICATION, TYPE, UPPER_BOUND,
};

const ARRAY: u16 = 0x01;
const ENUMERATION: u16 = 0x04;
const PARAMETER: u16 = 0x05;
const MEMBER: u16 = 0x0D;
const POINTER: u16 = 0x0F;
const STRUCTURE: u16 = 0x13;
const TYPEDEF: u16 = 0x16;
const UNION: u16 = 0x17;
const UNIT: u16 = 0x11;
const SUBRANGE: u16 = 0x21;
const BASE: u16 = 0x24;
const CONST: u16 = 0x26;
const SUBPROGRAM: u16 = 0x2E;
const VARIABLE: u16 = 0x34;
const VOLATILE: u16 = 0x35;
const RESTRICT: u16 = 0x37;
const SIGNED: [u64; 2] = [5, 6];
const MAX_DEPTH: usize = 64;
const POINTER_BYTES: u32 = 4;
const MAX_SHAPES: u32 = 1 << 20;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Member {
    pub name: String,
    pub offset: u32,
    pub bits: bool,
    pub shape: Shape,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Shape {
    Nothing,
    Scalar {
        size: u32,
        signed: bool,
    },
    Pointer(Option<usize>),
    Array {
        count: Option<u32>,
        item: Box<Shape>,
    },
    Group {
        name: String,
        size: u32,
        members: Vec<Member>,
    },
}

impl Shape {
    pub fn size(&self) -> Option<u32> {
        match self {
            Self::Nothing => None,
            Self::Scalar { size, .. } | Self::Group { size, .. } => Some(*size),
            Self::Pointer(_) => Some(POINTER_BYTES),
            Self::Array { count, item } => item.size()?.checked_mul((*count)?),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Signature {
    pub result: Shape,
    pub parameters: Vec<Shape>,
}

#[derive(Debug, Default)]
pub struct Declared {
    pub variables: BTreeMap<String, Shape>,
    pub functions: BTreeMap<String, Signature>,
    pub written: BTreeSet<String>,
    entries: Entries,
}

impl Declared {
    pub fn read(entries: Entries) -> Option<Self> {
        let reader = Reader::new(&entries);
        let (mut variables, mut functions) = (BTreeMap::new(), BTreeMap::new());
        let mut written = BTreeSet::new();
        for entry in unit_entries(&entries) {
            let origin = entry.entry(ORIGIN).or_else(|| entry.entry(SPECIFICATION));
            let named = match origin {
                Some(origin) => entries.get(&origin)?,
                None => entry,
            };
            let external = named.number(EXTERNAL).is_some();
            let Some(name) = named.text(NAME).filter(|_| external) else {
                continue;
            };
            if entry.tag == VARIABLE && origin.is_none() {
                let shape = reader.of(entry, 0)?;
                variables.entry(name.to_owned()).or_insert(shape);
            }
            if entry.tag == SUBPROGRAM {
                if entry.fields.contains_key(&LOW_ADDRESS) {
                    written.insert(name.to_owned());
                }
                let signature = reader.signature(named)?;
                functions.entry(name.to_owned()).or_insert(signature);
            }
        }
        Some(Self {
            variables,
            functions,
            written,
            entries,
        })
    }

    pub fn pointed(&self, shape: &Shape) -> Option<Shape> {
        let Shape::Pointer(Some(target)) = shape else {
            return None;
        };
        let reader = Reader::new(&self.entries);
        let found = reader.shape(*target, 0)?;
        (found != Shape::Nothing).then_some(found)
    }
}

fn unit_entries(entries: &Entries) -> impl Iterator<Item = &Entry> {
    let units = entries.values().filter(|entry| entry.tag == UNIT);
    let children = units.flat_map(|unit| &unit.children);
    children.filter_map(|at| entries.get(at))
}

struct Reader<'a> {
    entries: &'a Entries,
    left: Cell<u32>,
}

impl<'a> Reader<'a> {
    const fn new(entries: &'a Entries) -> Self {
        Self {
            entries,
            left: Cell::new(MAX_SHAPES),
        }
    }

    fn of(&self, entry: &Entry, depth: usize) -> Option<Shape> {
        match entry.entry(TYPE) {
            Some(target) => self.shape(target, depth),
            None => Some(Shape::Nothing),
        }
    }

    fn signature(&self, entry: &Entry) -> Option<Signature> {
        let children = entry.children.iter().filter_map(|at| self.entries.get(at));
        let parameters = children.filter(|child| child.tag == PARAMETER);
        Some(Signature {
            result: self.of(entry, 0)?,
            parameters: parameters
                .map(|child| self.of(child, 0))
                .collect::<Option<_>>()?,
        })
    }

    fn shape(&self, at: usize, depth: usize) -> Option<Shape> {
        let entry = self.entries.get(&at)?;
        self.left.set(self.left.get().checked_sub(1)?);
        if depth > MAX_DEPTH {
            return None;
        }
        let size = entry.number(BYTE_SIZE);
        let size = size.map(u32::try_from).transpose().ok()?;
        Some(match entry.tag {
            TYPEDEF | CONST | VOLATILE | RESTRICT => return self.of(entry, depth + 1),
            BASE => Shape::Scalar {
                size: size?,
                signed: SIGNED.contains(&entry.number(ENCODING)?),
            },
            ENUMERATION => Shape::Scalar {
                size: size?,
                signed: self.is_signed(entry, depth)?,
            },
            POINTER => Shape::Pointer(entry.entry(TYPE)),
            ARRAY => self.array(entry, depth)?,
            STRUCTURE | UNION => match size {
                Some(size) => Shape::Group {
                    name: entry.text(NAME).unwrap_or_default().to_owned(),
                    size,
                    members: self.members(entry, depth)?,
                },
                None => Shape::Nothing,
            },
            _ => Shape::Nothing,
        })
    }

    fn is_signed(&self, entry: &Entry, depth: usize) -> Option<bool> {
        if let Some(encoding) = entry.number(ENCODING) {
            return Some(SIGNED.contains(&encoding));
        }
        let base = self.of(entry, depth + 1)?;
        Some(matches!(base, Shape::Scalar { signed: true, .. }))
    }

    fn array(&self, entry: &Entry, depth: usize) -> Option<Shape> {
        let mut shape = self.of(entry, depth + 1)?;
        let children = entry.children.iter().filter_map(|at| self.entries.get(at));
        let ranges: Vec<&Entry> = children.filter(|child| child.tag == SUBRANGE).collect();
        for range in ranges.into_iter().rev() {
            let last = range.number(UPPER_BOUND).map(|last| last.checked_add(1));
            let count = match last {
                Some(count) => Some(count?),
                None => range.number(COUNT),
            };
            shape = Shape::Array {
                count: count.map(u32::try_from).transpose().ok()?,
                item: Box::new(shape),
            };
        }
        Some(shape)
    }

    fn members(&self, entry: &Entry, depth: usize) -> Option<Vec<Member>> {
        let children = entry.children.iter().filter_map(|at| self.entries.get(at));
        let members = children.filter(|child| child.tag == MEMBER);
        members.map(|child| self.member(child, depth)).collect()
    }

    fn member(&self, entry: &Entry, depth: usize) -> Option<Member> {
        let shape = self.of(entry, depth + 1)?;
        let bits = entry.number(BIT_SIZE).is_some();
        let offset = if bits {
            let unit = shape.size().filter(|size| *size > 0)?;
            let place = u32::try_from(entry.number(BIT_OFFSET)? / 8).ok()?;
            place / unit * unit
        } else {
            u32::try_from(entry.number(MEMBER_OFFSET).unwrap_or(0)).ok()?
        };
        Some(Member {
            name: entry.text(NAME).unwrap_or_default().to_owned(),
            offset,
            bits,
            shape,
        })
    }
}
