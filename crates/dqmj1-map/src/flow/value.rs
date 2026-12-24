use super::flags::EVERY;
use super::form::{Form, Root, divisor};
use super::kind::Kind;

const MAX_PLACES: usize = 4;
const MAX_PAIRS: usize = 64;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Value(Vec<(Form, u16)>);

impl Value {
    pub fn of(form: Form) -> Self {
        Self(vec![(form, EVERY)])
    }

    pub fn unknown() -> Self {
        Self::of(Form::unknown(Kind::Word))
    }

    pub const fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    pub fn forms(&self) -> impl Iterator<Item = &Form> {
        self.0.iter().map(|(form, _)| form)
    }

    pub fn flagged(&self) -> impl Iterator<Item = (Form, u16)> {
        self.0.iter().copied()
    }

    pub fn received(&self) -> impl Iterator<Item = Root> {
        self.forms().filter_map(Form::received)
    }

    pub fn single(&self) -> Option<&Form> {
        match self.0.as_slice() {
            [(form, _)] => Some(form),
            _ => None,
        }
    }

    pub fn under(&self, flags: u16) -> Self {
        let kept = self.0.iter().map(|(form, known)| (*form, known & flags));
        Self(kept.filter(|(_, flags)| *flags != 0).collect())
    }

    pub fn is_partial(&self) -> bool {
        self.0.iter().any(|(_, flags)| *flags != EVERY)
    }

    pub fn forget_flags(&mut self) {
        for (_, flags) in &mut self.0 {
            *flags = EVERY;
        }
    }

    pub fn flags(&self) -> u16 {
        self.0.iter().fold(0, |all, (_, flags)| all | flags)
    }

    pub fn doubted(&self) -> Self {
        self.map(Form::doubted)
    }

    pub fn map(&self, change: impl Fn(Form) -> Form) -> Self {
        let mut found = Self::default();
        for (form, flags) in &self.0 {
            found.add(change(*form), *flags);
        }
        found
    }

    pub fn with(&self, other: &Self, combine: impl Fn(Form, Form) -> Form) -> Self {
        let mut found = Self::default();
        if self.0.len() * other.0.len() > MAX_PAIRS {
            let any = Form::unknown(Kind::Word);
            for (form, flags) in &self.0 {
                found.add(combine(*form, any), *flags);
            }
            return found;
        }
        for (left, ours) in &self.0 {
            for (right, theirs) in &other.0 {
                if ours & theirs != 0 {
                    found.add(combine(*left, *right), ours & theirs);
                }
            }
        }
        found
    }

    pub fn join(&mut self, other: &Self) -> bool {
        let before = self.clone();
        for (form, flags) in &other.0 {
            self.add(*form, *flags);
        }
        *self != before
    }

    pub fn meet(&mut self, other: &Self, widens: bool) -> bool {
        let before = self.clone();
        if self.join(other) && widens {
            self.widen();
        }
        *self != before
    }

    fn widen(&mut self) {
        let widened = self.map(|form| match form.received() {
            Some(_) => form,
            None => Form {
                root: form.root,
                ..Form::unknown(Kind::Word)
            },
        });
        *self = widened;
    }

    pub fn add(&mut self, form: Form, flags: u16) {
        if form.received().is_some() {
            return self.insert(form, flags);
        }
        let covered = |(known, seen): &&mut (Form, u16)| {
            let same = known.offset == form.offset && known.steps == form.steps;
            known.received().is_none() && known.covers(&form) && (same || flags & !*seen == 0)
        };
        if let Some((_, seen)) = self.0.iter_mut().find(covered) {
            *seen |= flags;
            return;
        }
        let below = |(known, seen): &&mut (Form, u16)| {
            known.received().is_none() && known.spans(&form) && flags & !*seen == 0
        };
        if let Some((known, _)) = self.0.iter_mut().find(below) {
            known.descends = true;
            return;
        }
        self.0.retain(|(known, seen)| {
            let covered = known.received().is_none() && form.covers(known);
            !(covered && *seen & !flags == 0)
        });
        self.insert(form, flags);
        self.gather(form.root);
    }

    fn insert(&mut self, form: Form, flags: u16) {
        match self.0.binary_search_by(|(known, _)| known.cmp(&form)) {
            Ok(index) => {
                if let Some((_, seen)) = self.0.get_mut(index) {
                    *seen |= flags;
                }
            }
            Err(index) => self.0.insert(index, (form, flags)),
        }
    }

    fn gather(&mut self, root: Root) {
        let belongs = |form: &Form| form.root == root && form.received().is_none();
        let places: Vec<(Form, u16)> = self
            .0
            .iter()
            .filter(|(form, _)| belongs(form))
            .copied()
            .collect();
        let Some(((first, _), others)) = places.split_first() else {
            return;
        };
        if places.len() <= MAX_PLACES {
            return;
        }
        let (mut whole, mut gap) = (*first, 0);
        for (form, _) in others {
            whole.steps = whole.steps.and(form.steps);
            whole.kind = whole.kind.covering(form.kind);
            let distance = form.offset.wrapping_sub(first.offset).unsigned_abs();
            whole.offset = whole.offset.min(form.offset);
            whole.descends |= form.descends;
            gap = divisor(gap, distance);
        }
        whole.steps = whole.steps.with(gap);
        let flags = places.iter().fold(0, |all, (_, flags)| all | flags);
        self.0.retain(|(form, _)| !belongs(form));
        self.insert(whole, flags);
    }
}
