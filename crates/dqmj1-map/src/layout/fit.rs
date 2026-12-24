use std::fmt;

use super::types::{Member, Shape};

const WORD: u32 = 4;
const UNNAMED: &str = "unknown_";

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Fit {
    Exact,
    Unnamed,
    Sign,
    Loose,
    Unfollowed,
    Stride,
    Pointer,
    Straddles,
    Outside,
}

impl Fit {
    pub const fn motive(self) -> &'static str {
        match self {
            Self::Sign => "sign",
            Self::Outside => "outside",
            Self::Stride | Self::Pointer => "shape",
            _ => "across",
        }
    }
}

impl fmt::Display for Fit {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::Exact => "fits",
            Self::Unnamed => "reaches a field without a name",
            Self::Loose => "reaches a part of a field without a name",
            Self::Unfollowed => "has an index that is not followed",
            Self::Sign => "extends the sign of the field the other way",
            Self::Stride => "moves by a step that no array has",
            Self::Pointer => "goes through what is declared as no pointer",
            Self::Straddles => "straddles fields",
            Self::Outside => "is outside every field",
        })
    }
}

#[derive(Debug, Clone)]
pub struct Probe {
    pub offset: i64,
    pub steps: Vec<u32>,
    pub width: u32,
    pub signed: Option<bool>,
}

impl Probe {
    fn end(&self) -> i64 {
        self.offset + i64::from(self.width)
    }

    fn at(&self, offset: i64) -> Self {
        Self {
            offset,
            ..self.clone()
        }
    }

    fn take_steps(&mut self, size: u32, reach: Option<u32>) -> bool {
        let before = self.steps.len();
        self.steps.retain(|step| {
            let within = reach.is_none_or(|reach| *step <= reach);
            !(step.is_multiple_of(size) && within)
        });
        self.steps.len() < before
    }

    fn settled(&self, found: Fit) -> Fit {
        if self.steps.is_empty() {
            found
        } else if self.steps.contains(&1) {
            Fit::Unfollowed
        } else {
            Fit::Stride
        }
    }
}

pub type Found = (Fit, String);

pub fn fit(shape: &Shape, mut probe: Probe, pointed: bool, owner: &str) -> Found {
    if pointed && let Some(size) = shape.size().filter(|size| *size > 0) {
        let lies_alone = !matches!(shape, Shape::Group { .. });
        let whole = probe.offset.rem_euclid(size.into());
        if probe.take_steps(size, None) || lies_alone {
            probe.offset = whole;
        }
    }
    within(shape, probe, owner.to_owned())
}

fn within(shape: &Shape, probe: Probe, field: String) -> Found {
    match shape {
        Shape::Nothing => (Fit::Outside, field),
        Shape::Scalar { size, signed } => (scalar(&probe, *size, Some(*signed)), field),
        Shape::Pointer(_) => (scalar(&probe, WORD, None), field),
        Shape::Array { count, item } => array(*count, item, probe, field),
        Shape::Group {
            name,
            size,
            members,
        } => {
            let field = if name.is_empty() { field } else { name.clone() };
            let inside = probe.offset >= 0 && probe.end() <= (*size).into();
            if probe.width > WORD && inside {
                return (probe.settled(Fit::Exact), field);
            }
            group(members, &probe, &field)
        }
    }
}

fn scalar(probe: &Probe, size: u32, signed: Option<bool>) -> Fit {
    if probe.offset < 0 || probe.offset >= size.into() {
        return Fit::Outside;
    }
    if probe.offset != 0 || probe.width != size {
        return Fit::Straddles;
    }
    probe.settled(match (probe.signed, signed) {
        (Some(ours), Some(theirs)) if ours != theirs => Fit::Sign,
        _ => Fit::Exact,
    })
}

fn array(count: Option<u32>, item: &Shape, mut probe: Probe, field: String) -> Found {
    let Some(size) = item.size().filter(|size| *size > 0) else {
        return (Fit::Outside, field);
    };
    let reach = count.map(|count| count.saturating_sub(1).saturating_mul(size));
    let whole = count.map(|count| i64::from(count) * i64::from(size));
    let moves = probe.take_steps(size, reach);
    let begins = probe.offset >= 0 && whole.is_none_or(|whole| probe.offset < whole);
    if !moves && !begins {
        return (Fit::Outside, field);
    }
    if probe.width > WORD && probe.width > size {
        let start = if moves { 0 } else { probe.offset };
        let ends = whole.is_none_or(|whole| start + i64::from(probe.width) <= whole);
        let found = if ends { Fit::Exact } else { Fit::Outside };
        return (probe.settled(found), field);
    }
    probe.offset = probe.offset.rem_euclid(size.into());
    within(item, probe, field)
}

fn group(members: &[Member], probe: &Probe, owner: &str) -> Found {
    let mut best = (Fit::Outside, owner.to_owned());
    for member in members {
        let start = i64::from(member.offset);
        let size = member.shape.size().map(i64::from);
        let over = probe.offset >= start && size.is_none_or(|size| probe.offset < start + size);
        if !over {
            continue;
        }
        let field = format!("{owner}.{}", member.name);
        let inner = probe.at(probe.offset - start);
        let found = if member.name.starts_with(UNNAMED) {
            (unnamed(member, &inner), field)
        } else {
            part(member, inner, field)
        };
        if found.0 < best.0 {
            best = found;
        }
    }
    best
}

fn part(member: &Member, probe: Probe, field: String) -> Found {
    if member.bits {
        let size = member.shape.size().unwrap_or_default();
        return (scalar(&probe, size, None), field);
    }
    within(&member.shape, probe, field)
}

fn unnamed(member: &Member, probe: &Probe) -> Fit {
    let size = member.shape.size();
    if part(member, probe.clone(), String::new()).0 == Fit::Exact {
        return Fit::Unnamed;
    }
    if size.is_some_and(|size| probe.end() > size.into()) {
        return Fit::Straddles;
    }
    let mut inner = probe.clone();
    inner.take_steps(1, size);
    inner.settled(Fit::Loose)
}
