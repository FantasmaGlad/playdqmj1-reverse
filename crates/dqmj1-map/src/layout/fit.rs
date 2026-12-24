use std::fmt;

use super::types::{Member, Shape};

const WORD: u32 = 4;
const UNNAMED: &str = "unknown_";

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Fit {
    Exact,
    Unnamed,
    Unfollowed,
    Sign,
    Straddles,
    Outside,
}

impl fmt::Display for Fit {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::Exact => "fits",
            Self::Unnamed => "reaches a field without a name",
            Self::Unfollowed => "has an index that is not followed",
            Self::Sign => "extends the sign of the field the other way",
            Self::Straddles => "straddles fields",
            Self::Outside => "is outside every field",
        })
    }
}

#[derive(Debug, Clone, Copy)]
pub struct Probe<'a> {
    pub offset: i64,
    pub steps: &'a [u32],
    pub width: u32,
    pub signed: Option<bool>,
}

impl Probe<'_> {
    fn end(&self) -> i64 {
        self.offset + i64::from(self.width)
    }

    fn at(self, offset: i64) -> Self {
        Self { offset, ..self }
    }
}

#[derive(Debug, Default)]
struct Trail {
    strides: Vec<u32>,
    field: String,
}

pub fn fit(shape: &Shape, probe: Probe<'_>, pointed: bool, owner: &str) -> (Fit, String) {
    let mut trail = Trail {
        strides: Vec::new(),
        field: owner.to_owned(),
    };
    let mut probe = probe;
    if pointed && let Some(size) = shape.size().filter(|size| *size > 0) {
        trail.strides.push(size);
        if probe.steps.iter().any(|step| step.is_multiple_of(size)) {
            probe.offset = probe.offset.rem_euclid(size.into());
        }
    }
    let found = within(shape, probe, &mut trail);
    let followed = |step: &u32| trail.strides.iter().any(|size| step.is_multiple_of(*size));
    let judged = if found == Fit::Unnamed || probe.steps.iter().all(followed) {
        found
    } else if probe.steps.contains(&1) {
        Fit::Unfollowed
    } else {
        Fit::Straddles
    };
    (judged, trail.field)
}

fn within(shape: &Shape, probe: Probe<'_>, trail: &mut Trail) -> Fit {
    let size = shape.size().map(i64::from);
    if probe.offset < 0 || size.is_some_and(|size| probe.offset >= size) {
        let moves = matches!(shape, Shape::Array { .. }) && !probe.steps.is_empty();
        if !moves {
            return Fit::Outside;
        }
    }
    match shape {
        Shape::Nothing => Fit::Outside,
        Shape::Scalar { size, signed } => scalar(probe, *size, Some(*signed)),
        Shape::Pointer(_) => scalar(probe, WORD, None),
        Shape::Array { item, .. } => array(shape, item, probe, trail),
        Shape::Group { name, members, .. } => {
            if probe.width > WORD && size.is_some_and(|size| probe.end() <= size) {
                return Fit::Exact;
            }
            if !name.is_empty() {
                trail.field.clone_from(name);
            }
            group(members, probe, trail)
        }
    }
}

fn scalar(probe: Probe<'_>, size: u32, signed: Option<bool>) -> Fit {
    if probe.offset != 0 || probe.width != size {
        return Fit::Straddles;
    }
    match (probe.signed, signed) {
        (Some(ours), Some(theirs)) if ours != theirs => Fit::Sign,
        _ => Fit::Exact,
    }
}

fn array(whole: &Shape, item: &Shape, probe: Probe<'_>, trail: &mut Trail) -> Fit {
    let Some(size) = item.size().filter(|size| *size > 0) else {
        return Fit::Outside;
    };
    trail.strides.push(size);
    let moves = probe.steps.iter().any(|step| step.is_multiple_of(size));
    let end = whole.size().map(i64::from);
    let inside = probe.offset >= 0 && end.is_none_or(|end| probe.end() <= end);
    if !moves && !inside {
        return Fit::Outside;
    }
    if probe.width > WORD && probe.width > size {
        return if inside { Fit::Exact } else { Fit::Outside };
    }
    within(item, probe.at(probe.offset.rem_euclid(size.into())), trail)
}

fn group(members: &[Member], probe: Probe<'_>, trail: &mut Trail) -> Fit {
    let mut best = Fit::Outside;
    let owner = trail.field.clone();
    let mut field = owner.clone();
    for member in members {
        let start = i64::from(member.offset);
        let size = member.shape.size().map(i64::from);
        let over = probe.offset >= start && size.is_none_or(|size| probe.offset < start + size);
        if !over {
            continue;
        }
        let inner = probe.at(probe.offset - start);
        trail.field = format!("{owner}.{}", member.name);
        let found = if member.name.starts_with(UNNAMED) {
            let whole = size.is_none_or(|size| inner.end() <= size);
            if whole { Fit::Unnamed } else { Fit::Straddles }
        } else if member.bits {
            let size = member.shape.size().unwrap_or_default();
            scalar(
                Probe {
                    signed: None,
                    ..inner
                },
                size,
                None,
            )
        } else {
            within(&member.shape, inner, trail)
        };
        if found < best {
            best = found;
            field = std::mem::take(&mut trail.field);
        }
    }
    trail.field = field;
    best
}
