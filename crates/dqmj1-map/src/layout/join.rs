use std::collections::BTreeSet;

use super::types::{Declared, Place, Shape, Signature};

const TWO_TYPES: &str = "has two types in the objects";
const NOT_READ: &str = "leads to a type that is not read";

pub type Joined<T> = Result<T, &'static str>;

pub struct Joiner<'a> {
    pub objects: &'a [Declared],
    pairs: Vec<(Place, Place)>,
    seen: BTreeSet<(Place, Place)>,
}

impl<'a> Joiner<'a> {
    pub const fn new(objects: &'a [Declared]) -> Self {
        Self {
            objects,
            pairs: Vec::new(),
            seen: BTreeSet::new(),
        }
    }

    pub fn all<T>(
        &mut self,
        declared: &[&T],
        join: impl Fn(&mut Self, &T, &T) -> Joined<T>,
    ) -> Joined<Option<T>> {
        let Some(first) = declared.first() else {
            return Ok(None);
        };
        let mut known = join(self, first, first)?;
        for other in declared {
            known = join(self, &known, other)?;
        }
        while let Some((one, other)) = self.pairs.pop() {
            if self.seen.insert((one, other)) {
                self.shape(&self.at(one)?, &self.at(other)?)?;
            }
        }
        Ok(Some(known))
    }

    fn at(&self, place: Place) -> Joined<Shape> {
        let object = self.objects.get(place.object);
        let shape = object.and_then(|object| object.shape(place));
        shape.ok_or(NOT_READ)
    }

    fn definition(&mut self, name: &str) -> Option<Place> {
        let found: Vec<Place> = self
            .objects
            .iter()
            .filter_map(|object| object.groups.get(name).copied())
            .collect();
        let pairs = found.iter().zip(found.iter().skip(1));
        self.pairs.extend(pairs.map(|(one, other)| (*one, *other)));
        found.first().copied()
    }

    fn whole(&mut self, place: Place) -> Joined<Place> {
        Ok(match self.at(place)? {
            Shape::Incomplete(name) => self.definition(&name).unwrap_or(place),
            _ => place,
        })
    }

    pub fn signature(&mut self, one: &Signature, other: &Signature) -> Joined<Signature> {
        if one.parameters.len() != other.parameters.len() {
            return Err(TWO_TYPES);
        }
        let pairs = one.parameters.iter().zip(&other.parameters);
        Ok(Signature {
            result: self.shape(&one.result, &other.result)?,
            parameters: pairs
                .map(|(one, other)| self.shape(one, other))
                .collect::<Joined<_>>()?,
        })
    }

    pub fn shape(&mut self, one: &Shape, other: &Shape) -> Joined<Shape> {
        use Shape::{Array, Group, Incomplete, Pointer};
        match (one, other) {
            (Pointer(Some(one)), Pointer(Some(other))) => {
                let (one, other) = (self.whole(*one)?, self.whole(*other)?);
                if one != other {
                    self.pairs.push((one, other));
                }
                Ok(Pointer(Some(one)))
            }
            (
                Array { count, item },
                Array {
                    count: size,
                    item: other,
                },
            ) if count == size || count.is_none() || size.is_none() => {
                let (count, item) = (count.or(*size), Box::new(self.shape(item, other)?));
                Ok(Array { count, item })
            }
            (Group { .. }, Group { .. }) => self.group(one, other),
            (Incomplete(name), Group { name: theirs, .. }) if name == theirs => {
                self.shape(other, other)
            }
            (Group { name, .. }, Incomplete(theirs)) if name == theirs => Ok(one.clone()),
            (Incomplete(name), Incomplete(theirs)) if name == theirs => {
                match self.definition(name) {
                    Some(place) => self.at(place).and_then(|whole| self.shape(&whole, &whole)),
                    None => Ok(one.clone()),
                }
            }
            _ if one == other => Ok(one.clone()),
            _ => Err(TWO_TYPES),
        }
    }

    fn group(&mut self, one: &Shape, other: &Shape) -> Joined<Shape> {
        let (mut whole, mut left) = (one.clone(), other.clone());
        let (
            Shape::Group { members, .. },
            Shape::Group {
                members: others, ..
            },
        ) = (&mut whole, &mut left)
        else {
            return Err(TWO_TYPES);
        };
        for (member, other) in members.iter_mut().zip(others) {
            member.shape = self.shape(&member.shape, &other.shape)?;
            other.shape = member.shape.clone();
        }
        if whole == left {
            Ok(whole)
        } else {
            Err(TWO_TYPES)
        }
    }
}
