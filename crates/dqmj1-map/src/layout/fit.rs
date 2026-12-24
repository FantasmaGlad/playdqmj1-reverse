use std::fmt;

use super::types::{Member, Shape, UNNAMED};

const WORD: u32 = 4;
const MAIN_MEMORY: u32 = 0x0040_0000;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Fit {
    Exact,
    Unnamed,
    Skipping,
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
            Self::Skipping => "skips elements",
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
    pub copies: bool,
    pub skips: bool,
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
        let within = |step: u32| reach.is_none_or(|reach| step <= reach);
        let steps = self.steps.iter();
        let (taken, left) = steps.partition(|step| step.is_multiple_of(size) && within(**step));
        self.steps = left;
        let pace = pace(&taken);
        self.skips |= !self.copies && pace > size.max(self.width);
        !taken.is_empty()
    }

    const fn takes_words(&self) -> bool {
        self.width > WORD || self.copies
    }

    fn settled(&self, found: Fit) -> Fit {
        if self.steps.is_empty() {
            let skips = self.skips && found == Fit::Exact;
            if skips { Fit::Skipping } else { found }
        } else if self.steps.contains(&1) {
            Fit::Unfollowed
        } else {
            Fit::Stride
        }
    }
}

pub type Found = (Fit, String);

pub fn fit(shape: &Shape, mut probe: Probe, pointed: bool, owner: &str) -> Found {
    let owner = owner.to_owned();
    let Some(size) = shape.size().filter(|size| pointed && *size > 0) else {
        return within(shape, probe, owner);
    };
    if !matches!(shape, Shape::Group { .. }) {
        probe.offset = probe.offset.rem_euclid(size.into());
        return array(None, shape, probe, owner);
    }
    let alone = within(shape, probe.clone(), owner.clone());
    if probe.steps.iter().any(|step| step.is_multiple_of(size)) {
        let among = array(None, shape, probe, owner);
        return if alone.0 < among.0 { alone } else { among };
    }
    alone
}

fn pace(steps: &[u32]) -> u32 {
    steps.iter().fold(0, |mut pace, step| {
        let mut left = *step;
        while left != 0 {
            (pace, left) = (left, pace % left);
        }
        pace
    })
}

fn is_edge(shape: &Shape, offset: i64) -> bool {
    match shape {
        Shape::Array { item, .. } => {
            let size = item.size().filter(|size| *size > 0);
            size.is_some_and(|size| is_edge(item, offset.rem_euclid(size.into())))
        }
        Shape::Group { members, .. } => {
            let inner = |member: &Member| offset - i64::from(member.offset);
            let mut over = members.iter().filter(|member| {
                let size = member.shape.size().map(i64::from);
                inner(member) > 0 && size.is_none_or(|size| inner(member) < size)
            });
            let ends = |member: &Member| {
                member.name.starts_with(UNNAMED) || is_edge(&member.shape, inner(member))
            };
            over.clone().next().is_none() || over.any(ends)
        }
        _ => offset == 0,
    }
}

fn block(shape: &Shape, size: u32, probe: &Probe) -> Option<Fit> {
    let inside = probe.offset >= 0 && probe.end() <= size.into();
    let width = i64::from(probe.width);
    let lands = |start: i64| is_edge(shape, start) && is_edge(shape, start + width);
    if !inside || !probe.takes_words() || !lands(probe.offset) {
        return None;
    }
    let turn = pace(&probe.steps);
    if turn == 0 || !probe.copies {
        return Some(probe.settled(Fit::Exact));
    }
    let mut starts = (probe.offset..=i64::from(size) - width).step_by(turn as usize);
    (size <= MAIN_MEMORY && starts.all(lands)).then_some(Fit::Exact)
}

fn within(shape: &Shape, probe: Probe, field: String) -> Found {
    match shape {
        Shape::Nothing | Shape::Incomplete(_) => (Fit::Outside, field),
        Shape::Scalar { size, signed } => (scalar(&probe, *size, Some(*signed)), field),
        Shape::Pointer(_) => (scalar(&probe, WORD, None), field),
        Shape::Array { count, item } => array(*count, item, probe, field),
        Shape::Group {
            name,
            size,
            members,
        } => {
            let field = if name.is_empty() { field } else { name.clone() };
            let found = group(members, &probe, &field);
            if found.0 <= Fit::Skipping {
                return found;
            }
            match block(shape, *size, &probe) {
                Some(fit) => (fit, field),
                None => found,
            }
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
    let before = if moves { whole.unwrap_or(i64::MAX) } else { 0 };
    if probe.offset < -before || whole.is_some_and(|whole| probe.offset >= whole) {
        return (Fit::Outside, field);
    }
    let inner = probe.offset.rem_euclid(size.into());
    if probe.takes_words() && probe.width > size {
        let start = if moves { inner } else { probe.offset };
        let end = start + i64::from(probe.width);
        if whole.is_some_and(|whole| end > whole) {
            return (Fit::Outside, field);
        }
        let lands = is_edge(item, inner) && is_edge(item, end.rem_euclid(size.into()));
        let found = if lands { Fit::Exact } else { Fit::Straddles };
        return (probe.settled(found), field);
    }
    probe.offset = inner;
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
    if part(member, probe.clone(), String::new()).0 <= Fit::Skipping {
        return Fit::Unnamed;
    }
    if size.is_some_and(|size| probe.end() > size.into()) {
        return Fit::Straddles;
    }
    let mut inner = probe.clone();
    inner.take_steps(1, size);
    inner.settled(Fit::Loose)
}
