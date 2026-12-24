use super::tree::{Tree, Typed};
use super::types::{Shape, Signature};
use crate::check::Key;
use crate::facts::Place;
use crate::flow::{Base, FunctionFlow, Reach, Word};

const WORD: u32 = 4;
const REGISTERS: usize = 4;
const UNNAMED: &str = "unknown_";

pub enum Target {
    Untyped,
    NoPointer(String),
    Typed(Aim),
}

pub struct Aim {
    pub name: String,
    pub shape: Shape,
    pub offset: i64,
    pub pointed: bool,
}

#[derive(Clone, Copy)]
enum Leaf<'a> {
    Known(&'a Shape),
    Unnamed,
    Absent,
}

pub fn target(tree: &Tree, function: Key, flow: Option<&FunctionFlow>, reach: &Reach) -> Target {
    match reach.base {
        Base::Fixed(place) => fixed(tree, place, reach),
        Base::Loaded(place) => {
            let over = place
                .module
                .and_then(|module| tree.variable_over(module, place.address));
            let Some((start, typed)) = over else {
                return Target::Untyped;
            };
            let leaf = leaf(&typed.shape, place.address - start);
            through(tree, format!("*{}", typed.name), typed.object, leaf, reach)
        }
        Base::Argument(word) => {
            let known = flow.is_some_and(|flow| flow.arguments.contains(&word));
            let Some(typed) = tree.functions.get(&function).filter(|_| known) else {
                return Target::Untyped;
            };
            let name = format!("{}.{word}", typed.name);
            through(
                tree,
                name,
                typed.object,
                parameter(&typed.shape, word),
                reach,
            )
        }
        Base::Result(callee) => {
            let callee = callee.and_then(|callee| Some((callee.module?, callee.address)));
            let Some(typed) = callee.and_then(|callee| tree.functions.get(&callee)) else {
                return Target::Untyped;
            };
            let name = format!("{}.result", typed.name);
            let result = Leaf::Known(&typed.shape.result);
            through(tree, name, typed.object, result, reach)
        }
        Base::Unknown => Target::Untyped,
    }
}

fn fixed(tree: &Tree, place: Place, reach: &Reach) -> Target {
    let exact = place.address.wrapping_add_signed(reach.offset);
    let over = place.module.and_then(|module| {
        let over = tree.variable_over(module, place.address);
        over.or_else(|| tree.variable_over(module, exact))
    });
    over.map_or(Target::Untyped, |(start, typed): (u32, &Typed<Shape>)| {
        Target::Typed(Aim {
            name: typed.name.clone(),
            shape: typed.shape.clone(),
            offset: i64::from(place.address) + i64::from(reach.offset) - i64::from(start),
            pointed: false,
        })
    })
}

fn through(tree: &Tree, name: String, object: usize, leaf: Leaf<'_>, reach: &Reach) -> Target {
    let pointer = match leaf {
        Leaf::Known(pointer @ Shape::Pointer(_)) => pointer,
        Leaf::Unnamed => return Target::Untyped,
        _ if reach.steps.contains(&1) => return Target::Untyped,
        _ => return Target::NoPointer(name),
    };
    let shape = tree
        .objects
        .get(object)
        .and_then(|object| object.pointed(pointer));
    shape.map_or(Target::Untyped, |shape| {
        Target::Typed(Aim {
            name,
            shape,
            offset: reach.offset.into(),
            pointed: true,
        })
    })
}

fn leaf(shape: &Shape, offset: u32) -> Leaf<'_> {
    match shape {
        Shape::Scalar { .. } | Shape::Pointer(_) if offset == 0 => Leaf::Known(shape),
        Shape::Array { item, .. } => {
            let inner = item.size().and_then(|size| offset.checked_rem(size));
            inner.map_or(Leaf::Absent, |inner| leaf(item, inner))
        }
        Shape::Group { members, .. } => {
            let mut found = Leaf::Absent;
            for member in members {
                let Some(inner) = offset.checked_sub(member.offset) else {
                    continue;
                };
                if member.shape.size().is_some_and(|size| inner >= size) {
                    continue;
                }
                match leaf(&member.shape, inner) {
                    pointer @ Leaf::Known(Shape::Pointer(_)) => return pointer,
                    _ if member.name.starts_with(UNNAMED) => found = Leaf::Unnamed,
                    other if matches!(found, Leaf::Absent) => found = other,
                    _ => {}
                }
            }
            found
        }
        _ => Leaf::Absent,
    }
}

fn parameter(signature: &Signature, word: Word) -> Leaf<'_> {
    let hidden = matches!(signature.result, Shape::Group { size, .. } if size > WORD);
    let mut next = usize::from(hidden);
    let wanted = match word {
        Word::Register(register) => Some(usize::from(register)),
        Word::Stack(index) => usize::try_from(index)
            .ok()
            .and_then(|index| REGISTERS.checked_add(index)),
    };
    let Some(wanted) = wanted else {
        return Leaf::Absent;
    };
    if hidden && wanted == 0 {
        return Leaf::Unnamed;
    }
    for shape in &signature.parameters {
        let words = shape.size().unwrap_or(WORD).div_ceil(WORD);
        let words = usize::try_from(words).unwrap_or(usize::MAX);
        if matches!(shape, Shape::Scalar { size: 8, .. }) {
            next = next.next_multiple_of(2);
        }
        let end = next.saturating_add(words);
        if (next..end).contains(&wanted) {
            let inner = u32::try_from(wanted - next).ok();
            let inner = inner.and_then(|inner| inner.checked_mul(WORD));
            return inner.map_or(Leaf::Absent, |inner| leaf(shape, inner));
        }
        next = end;
    }
    Leaf::Absent
}
