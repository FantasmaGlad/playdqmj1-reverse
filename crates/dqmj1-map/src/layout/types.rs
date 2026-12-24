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
pub const UNNAMED: &str = "unknown_";

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Place {
    pub object: usize,
    pub entry: usize,
}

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
    Incomplete(String),
    Scalar {
        size: u32,
        signed: bool,
    },
    Pointer(Option<Place>),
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
            Self::Nothing | Self::Incomplete(_) => None,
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
pub struct Names {
    pub variables: BTreeMap<String, Vec<Shape>>,
    pub functions: BTreeMap<String, Vec<Signature>>,
}

#[derive(Debug, Default)]
pub struct Declared {
    pub public: Names,
    pub private: Names,
    pub groups: BTreeMap<String, Place>,
    pub written: BTreeSet<String>,
    entries: Entries,
}

impl Declared {
    pub fn read(entries: Entries, object: usize) -> Option<Self> {
        let reader = Reader::new(&entries, object);
        let (mut public, mut private) = (Names::default(), Names::default());
        let (mut groups, mut written) = (BTreeMap::new(), BTreeSet::new());
        for (at, entry) in unit_entries(&entries) {
            let origin = entry.entry(ORIGIN).or_else(|| entry.entry(SPECIFICATION));
            let named = match origin {
                Some(origin) => entries.get(&origin)?,
                None => entry,
            };
            let Some(name) = named.text(NAME) else {
                continue;
            };
            let linkage = match named.number(EXTERNAL) {
                Some(_) => &mut public,
                None => &mut private,
            };
            let name = name.to_owned();
            match entry.tag {
                VARIABLE if origin.is_none() || entry.entry(TYPE).is_some() => {
                    let shape = reader.of(entry, 0)?;
                    linkage.variables.entry(name).or_default().push(shape);
                }
                SUBPROGRAM => {
                    if entry.fields.contains_key(&LOW_ADDRESS) {
                        written.insert(name.clone());
                    }
                    let signature = reader.signature(named)?;
                    linkage.functions.entry(name).or_default().push(signature);
                }
                STRUCTURE | UNION if entry.number(BYTE_SIZE).is_some() => {
                    groups.entry(name).or_insert(Place { object, entry: at });
                }
                _ => {}
            }
        }
        Some(Self {
            public,
            private,
            groups,
            written,
            entries,
        })
    }

    pub fn shape(&self, place: Place) -> Option<Shape> {
        Reader::new(&self.entries, place.object).shape(place.entry, 0)
    }
}

fn unit_entries(entries: &Entries) -> impl Iterator<Item = (usize, &Entry)> {
    let units = entries.values().filter(|entry| entry.tag == UNIT);
    let children = units.flat_map(|unit| &unit.children);
    children.filter_map(|at| Some((*at, entries.get(at)?)))
}

struct Reader<'a> {
    object: usize,
    entries: &'a Entries,
    left: Cell<u32>,
}

impl<'a> Reader<'a> {
    const fn new(entries: &'a Entries, object: usize) -> Self {
        Self {
            object,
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
            POINTER => Shape::Pointer(entry.entry(TYPE).map(|entry| Place {
                object: self.object,
                entry,
            })),
            ARRAY => self.array(entry, depth)?,
            STRUCTURE | UNION => match size {
                Some(size) => Shape::Group {
                    name: entry.text(NAME).unwrap_or_default().to_owned(),
                    size,
                    members: self.members(entry, depth)?,
                },
                None => Shape::Incomplete(entry.text(NAME).unwrap_or_default().to_owned()),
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
