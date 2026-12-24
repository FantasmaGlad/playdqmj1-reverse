use std::collections::BTreeMap;

use crate::json::{Value, inline};

const SHOWN: usize = 40;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Tally {
    pub fitting: usize,
    pub skipping: usize,
    pub unnamed: usize,
    pub unfollowed: usize,
    pub converted: usize,
    pub excused: usize,
    pub refused: usize,
}

impl Tally {
    const fn counts(&self) -> [(&'static str, usize); 7] {
        [
            ("fitting", self.fitting),
            ("skipping", self.skipping),
            ("unnamed", self.unnamed),
            ("unfollowed", self.unfollowed),
            ("converted", self.converted),
            ("excused", self.excused),
            ("refused", self.refused),
        ]
    }

    const fn add(&mut self, other: &Self) {
        self.fitting += other.fitting;
        self.skipping += other.skipping;
        self.unnamed += other.unnamed;
        self.unfollowed += other.unfollowed;
        self.converted += other.converted;
        self.excused += other.excused;
        self.refused += other.refused;
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Conversion {
    pub field: String,
    pub kept: usize,
    pub contrary: usize,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Report {
    pub owners: BTreeMap<String, Tally>,
    pub untyped: BTreeMap<String, usize>,
    pub undeclared: Vec<String>,
    pub conversions: Vec<Conversion>,
    pub excused: Vec<String>,
    pub refused: Vec<String>,
}

fn count(count: usize) -> Value {
    Value::Number(count as u64)
}

fn counted<const N: usize>(counts: [(&'static str, usize); N]) -> Vec<(String, Value)> {
    let counts = counts.into_iter();
    counts
        .map(|(name, found)| (name.to_owned(), count(found)))
        .collect()
}

fn spelled<const N: usize>(counts: [(&'static str, usize); N]) -> String {
    let counts = counts.map(|(name, found)| format!("{name}={found}"));
    counts.join(" ")
}

impl Report {
    pub fn owner(&mut self, field: &str) -> &mut Tally {
        let owner = field.split_once('.').map_or(field, |(owner, _)| owner);
        self.owners.entry(owner.to_owned()).or_default()
    }

    pub fn total(&self) -> Tally {
        let mut total = Tally::default();
        self.owners.values().for_each(|tally| total.add(tally));
        total
    }

    pub fn untyped_count(&self) -> usize {
        self.untyped.values().sum()
    }

    pub fn is_accepted(&self) -> bool {
        let total = self.total();
        self.refused.is_empty() && total.fitting + total.skipping > 0
    }

    fn bases(&self) -> Vec<(&String, usize)> {
        let mut bases: Vec<_> = self
            .untyped
            .iter()
            .map(|(base, count)| (base, *count))
            .collect();
        bases.sort_by_key(|(_, count)| std::cmp::Reverse(*count));
        bases
    }

    pub fn to_json(&self) -> String {
        let list = |lines: &[String]| Value::List(lines.iter().map(Value::text).collect());
        let owners = self.owners.iter().map(|(owner, tally)| {
            let mut members = vec![("name".to_owned(), Value::text(owner))];
            members.extend(counted(tally.counts()));
            Value::Object(members)
        });
        let conversions = self.conversions.iter().map(|known| {
            Value::object([
                ("field", Value::text(&known.field)),
                ("kept", count(known.kept)),
                ("contrary", count(known.contrary)),
            ])
        });
        let bases = self.bases().into_iter().map(|(base, found)| {
            Value::object([("base", Value::text(base)), ("accesses", count(found))])
        });
        let mut members = vec![
            ("schema".to_owned(), Value::Number(3)),
            ("accepted".to_owned(), Value::Bool(self.is_accepted())),
        ];
        members.extend(counted(self.total().counts()));
        members.extend(counted([("untyped", self.untyped_count())]));
        members.extend([
            ("owners".to_owned(), Value::List(owners.collect())),
            ("conversions".to_owned(), Value::List(conversions.collect())),
            ("bases".to_owned(), Value::List(bases.collect())),
            ("undeclared".to_owned(), list(&self.undeclared)),
            ("excuses".to_owned(), list(&self.excused)),
            ("refusals".to_owned(), list(&self.refused)),
        ]);
        inline(&Value::Object(members)) + "\n"
    }

    pub fn to_text(&self) -> String {
        let mut lines = Vec::new();
        for (owner, tally) in &self.owners {
            lines.push(format!("{owner}: {}", spelled(tally.counts())));
        }
        for Conversion {
            field,
            kept,
            contrary,
        } in &self.conversions
        {
            lines.push(format!(
                "{field} is converted: kept={kept} contrary={contrary}"
            ));
        }
        for name in &self.undeclared {
            lines.push(format!("{name} is declared in no object"));
        }
        let bases = self.bases();
        for (base, found) in bases.iter().take(SHOWN) {
            lines.push(format!("{base} has no type: accesses={found}"));
        }
        if bases.len() > SHOWN {
            let hidden = bases.len() - SHOWN;
            lines.push(format!(
                "{hidden} other bases have no type, --json lists them"
            ));
        }
        lines.extend(self.excused.iter().cloned());
        lines.extend(self.refused.iter().cloned());
        let total = self.total();
        if total.fitting + total.skipping == 0 {
            lines.push("no access fits a type: nothing is proven".to_owned());
        }
        let status = if self.is_accepted() { "OK" } else { "REFUSED" };
        let untyped = self.untyped_count();
        lines.push(format!(
            "status={status} {} untyped={untyped}",
            spelled(total.counts())
        ));
        lines.join("\n") + "\n"
    }
}
