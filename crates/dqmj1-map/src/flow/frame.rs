use std::collections::{BTreeMap, BTreeSet};

use super::form::{Form, Root, Word};
use super::kind::Kind;
use super::value::Value;

const WORD: i32 = 4;

#[derive(Debug, Clone, PartialEq, Eq)]
struct Piece {
    end: i32,
    whole: bool,
    value: Value,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Frame {
    pieces: BTreeMap<i32, Piece>,
    pub exposed: Option<i32>,
    pub published: Option<i32>,
}

#[derive(Debug, Clone, Default)]
pub struct Read {
    pub value: Value,
    pub used: BTreeSet<Root>,
}

impl Frame {
    pub fn load(&self, offset: i32, width: u8, kind: Kind) -> Read {
        let end = offset.wrapping_add(width.into());
        if let Some(piece) = self.pieces.get(&offset)
            && piece.whole
            && piece.end == end
        {
            return Read {
                value: piece.value.map(|form| narrowed(form, width, kind)),
                used: BTreeSet::new(),
            };
        }
        let mut read = Read {
            value: Value::of(Form::unknown(kind)),
            used: BTreeSet::new(),
        };
        let mut reached = offset;
        for (start, piece) in self.over(offset, end) {
            if reached < start {
                read.used.extend(received_above(reached, start));
            }
            read.used.extend(piece.value.received());
            reached = piece.end;
        }
        if reached == offset && width == 4 && offset >= 0 && offset % WORD == 0 {
            read.value = Value::of(Form::at(stacked(offset), 0));
        }
        if reached < end {
            read.used.extend(received_above(reached, end));
        }
        read
    }

    fn over(&self, start: i32, end: i32) -> impl Iterator<Item = (i32, &Piece)> {
        let from = start.saturating_sub(8);
        self.pieces
            .range(from..end)
            .filter(move |(_, piece)| piece.end > start)
            .map(|(&start, piece)| (start, piece))
    }

    pub fn store(&mut self, offset: i32, width: u8, value: Value) {
        let end = offset.wrapping_add(width.into());
        let over: Vec<(i32, Piece)> = self
            .over(offset, end)
            .map(|(start, piece)| (start, piece.clone()))
            .collect();
        for (start, piece) in over {
            self.pieces.remove(&start);
            for (from, to) in [(start, offset), (end, piece.end)] {
                if from < to {
                    let rest = Piece {
                        end: to,
                        whole: false,
                        value: piece.value.clone(),
                    };
                    self.pieces.insert(from, rest);
                }
            }
        }
        let whole = true;
        self.pieces.insert(offset, Piece { end, whole, value });
    }

    pub fn blur(&mut self, from: i32) {
        for (_, piece) in self.pieces.range_mut(from.saturating_sub(8)..) {
            if piece.end > from {
                piece.value = piece.value.doubted();
                piece.value.join(&Value::unknown());
            }
        }
    }

    pub fn is_partial(&self) -> bool {
        self.pieces.values().any(|piece| piece.value.is_partial())
    }

    pub fn is_below(&self, stack: i32) -> bool {
        self.pieces.values().any(|piece| piece.end <= stack)
    }

    pub fn release(&mut self, below: i32) {
        self.pieces.retain(|_, piece| piece.end > below);
    }

    pub fn received_from(&self, from: i32) -> BTreeSet<Root> {
        let pieces = self.pieces.values().filter(|piece| piece.end > from);
        let mut found: BTreeSet<Root> = pieces.flat_map(|piece| piece.value.received()).collect();
        let homed = self.pieces.values().any(|piece| {
            let holds = |root| matches!(root, Root::Argument { sure: true, .. });
            piece.end == 0 && from < 0 && piece.value.received().any(holds)
        });
        if from >= 0 || homed {
            found.insert(stacked(from.max(0) & !(WORD - 1)));
        }
        found
    }

    pub fn words_from(&self, from: i32) -> impl Iterator<Item = (u32, &Value)> {
        let pieces = self.pieces.range(from..);
        pieces.filter_map(move |(offset, piece)| {
            let distance = u32::try_from(offset.checked_sub(from)?).ok()?;
            Some((distance / WORD.unsigned_abs(), &piece.value))
        })
    }

    pub fn under(&self, flags: u16) -> Self {
        let mut kept = self.clone();
        kept.each(|value| *value = value.under(flags));
        kept
    }

    pub fn each(&mut self, change: impl Fn(&mut Value)) {
        for piece in self.pieces.values_mut() {
            change(&mut piece.value);
        }
    }

    pub fn join(&mut self, other: &Self, flags: (u16, u16), widens: bool) -> bool {
        let mut changed = lower(&mut self.exposed, other.exposed);
        changed |= lower(&mut self.published, other.published);
        for (&offset, theirs) in &other.pieces {
            match self.pieces.get_mut(&offset) {
                Some(ours) if ours.end == theirs.end => {
                    changed |= ours.value.meet(&theirs.value, widens);
                    changed |= ours.whole && !theirs.whole;
                    ours.whole &= theirs.whole;
                }
                _ => changed |= self.meet(offset, theirs, flags.0, widens),
            }
        }
        for (offset, ours) in &mut self.pieces {
            let known = other.pieces.get(offset);
            if known.is_none_or(|theirs| theirs.end != ours.end) {
                let read = other.default_at(*offset, ours.end);
                changed |= ours.value.meet(&read.under(flags.1), widens);
            }
        }
        changed
    }

    fn meet(&mut self, offset: i32, theirs: &Piece, flags: u16, widens: bool) -> bool {
        let mut value = self.default_at(offset, theirs.end).under(flags);
        value.join(&theirs.value);
        let over: Vec<i32> = self
            .over(offset, theirs.end)
            .map(|(start, _)| start)
            .collect();
        if over.is_empty() {
            let piece = Piece { value, ..*theirs };
            self.pieces.insert(offset, piece);
            return true;
        }
        let mut changed = false;
        for start in over {
            if let Some(piece) = self.pieces.get_mut(&start) {
                changed |= piece.value.meet(&value, widens);
                changed |= piece.whole;
                piece.whole = false;
            }
        }
        changed
    }

    fn default_at(&self, offset: i32, end: i32) -> Value {
        let mut found = Value::default();
        for (_, piece) in self.over(offset, end) {
            found.join(&piece.value);
        }
        if found.is_empty() {
            let form = if offset >= 0 {
                Form::at(stacked(offset & !(WORD - 1)), 0)
            } else {
                Form::unknown(Kind::Word)
            };
            return Value::of(form);
        }
        found
    }
}

fn lower(known: &mut Option<i32>, other: Option<i32>) -> bool {
    let lowest = match (*known, other) {
        (Some(ours), Some(theirs)) => Some(ours.min(theirs)),
        (ours, theirs) => ours.or(theirs),
    };
    let changed = *known != lowest;
    *known = lowest;
    changed
}

fn stacked(offset: i32) -> Root {
    Root::Argument {
        word: Word::Stack(offset.unsigned_abs() / WORD.unsigned_abs()),
        sure: true,
    }
}

fn received_above(start: i32, end: i32) -> impl Iterator<Item = Root> {
    let first = start.max(0) & !(WORD - 1);
    (first..end).step_by(4).map(stacked)
}

fn narrowed(form: Form, width: u8, kind: Kind) -> Form {
    if width >= 4 {
        return form;
    }
    let (low, high) = kind.range();
    match form
        .as_number()
        .map(|number| i64::from(number.cast_signed()))
    {
        Some(number) if (low..=high).contains(&number) => form,
        _ => Form::unknown(kind),
    }
}
