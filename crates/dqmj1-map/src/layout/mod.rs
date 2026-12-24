mod elf;
mod entries;
mod fit;
mod justified;
mod tree;
mod types;

use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

use self::fit::{Fit, Probe, fit};
use self::justified::Excuse;
use self::tree::Tree;
use self::types::{Shape, Signature};
use crate::MapError;
use crate::check::{Key, check, check_facts, read_accesses};
use crate::flow::{Base, Reach, Word};
use crate::json::{Value, inline};

const WORD: u32 = 4;
const REGISTERS: usize = 4;

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Report {
    pub fitting: usize,
    pub unnamed: usize,
    pub unfollowed: usize,
    pub converted: usize,
    pub untyped: usize,
    pub excused: Vec<String>,
    pub refused: Vec<String>,
}

#[derive(Debug, Default)]
struct Signs {
    kept: usize,
    contrary: Vec<Refusal>,
}

#[derive(Debug, Default)]
struct Verdicts {
    report: Report,
    signs: BTreeMap<String, Signs>,
    refused: Vec<Refusal>,
}

#[derive(Debug, PartialEq, Eq, PartialOrd, Ord)]
struct Refusal {
    function: Key,
    site: u32,
    text: String,
}

impl Report {
    fn counts(&self) -> [(&'static str, usize); 7] {
        [
            ("fitting", self.fitting),
            ("unnamed", self.unnamed),
            ("unfollowed", self.unfollowed),
            ("converted", self.converted),
            ("untyped", self.untyped),
            ("excused", self.excused.len()),
            ("refused", self.refused.len()),
        ]
    }

    pub fn is_accepted(&self) -> bool {
        self.refused.is_empty() && self.fitting > 0
    }

    pub fn to_json(&self) -> String {
        let count = |count: usize| Value::Number(count as u64);
        let list = |lines: &[String]| Value::List(lines.iter().map(Value::text).collect());
        let mut members: Vec<(String, Value)> = vec![
            ("schema".to_owned(), Value::Number(1)),
            ("accepted".to_owned(), Value::Bool(self.is_accepted())),
        ];
        let counts = self.counts();
        members.extend(counts.map(|(name, found)| (name.to_owned(), count(found))));
        members.push(("excuses".to_owned(), list(&self.excused)));
        members.push(("refusals".to_owned(), list(&self.refused)));
        inline(&Value::Object(members)) + "\n"
    }

    pub fn to_text(&self) -> String {
        let counts = self.counts().map(|(name, found)| format!("{name}={found}"));
        let mut lines = [&self.excused[..], &self.refused].concat();
        if self.fitting == 0 {
            lines.push("no access fits a type: nothing is proven".to_owned());
        }
        let status = if self.is_accepted() { "OK" } else { "REFUSED" };
        lines.push(format!("status={status} {}", counts.join(" ")));
        lines.join("\n") + "\n"
    }
}

pub fn compare(map: &Path, root: &Path, objects: &Path) -> Result<Report, MapError> {
    check(map)?;
    let charted = check_facts(map)?.charted;
    let tree = Tree::read(root, objects, &charted)?;
    let excuses = justified::read(root)?;
    let accesses = read_accesses(map)?;
    let mut verdicts = Verdicts::default();
    let mut sites: BTreeSet<(Key, u32)> = BTreeSet::new();
    for module in &accesses {
        for function in &module.functions {
            let owner = (module.module, function.address);
            for reach in &function.accesses {
                sites.insert((owner, reach.site));
                judge(&tree, owner, reach, &mut verdicts);
            }
        }
    }
    let Verdicts {
        mut report,
        signs,
        mut refused,
    } = verdicts;
    for signs in signs.into_values() {
        if signs.contrary.len() > signs.kept {
            refused.extend(signs.contrary);
        } else {
            report.converted += signs.contrary.len();
        }
    }
    for excuse in &excuses {
        if let Err(reason) = pardon(&tree, excuse, &sites, &mut refused, &mut report) {
            let (file, line) = (justified::FILE, excuse.line);
            report
                .refused
                .push(format!("{file}: line {line}: {reason}"));
        }
    }
    refused.sort();
    report
        .refused
        .extend(refused.into_iter().map(|refusal| refusal.text));
    Ok(report)
}

fn pardon(
    tree: &Tree,
    excuse: &Excuse,
    sites: &BTreeSet<(Key, u32)>,
    refused: &mut Vec<Refusal>,
    report: &mut Report,
) -> Result<(), String> {
    let (name, site) = (&excuse.function, excuse.site);
    let function = tree.names.get(name);
    let function = *function.ok_or_else(|| format!("{name} names no function"))?;
    if !sites.contains(&(function, site)) {
        return Err(format!("{site:#010x} is no access of {name}"));
    }
    let aimed = |refusal: &Refusal| (refusal.function, refusal.site) == (function, site);
    let (pardoned, kept): (Vec<Refusal>, _) = refused.drain(..).partition(aimed);
    *refused = kept;
    if pardoned.is_empty() {
        return Err(format!("the access {site:#010x} of {name} needs no excuse"));
    }
    let proof = &excuse.proof;
    let lines = pardoned.into_iter().map(|refusal| refusal.text);
    report
        .excused
        .extend(lines.map(|text| format!("{text}, excused: {proof}")));
    Ok(())
}

struct Target {
    name: String,
    shape: Shape,
    offset: i64,
    pointed: bool,
}

fn judge(tree: &Tree, function: Key, reach: &Reach, verdicts: &mut Verdicts) {
    let report = &mut verdicts.report;
    let Some(target) = target(tree, function, reach) else {
        report.untyped += 1;
        return;
    };
    let probe = Probe {
        offset: target.offset,
        steps: &reach.steps,
        width: reach.width,
        signed: reach.signed,
    };
    let (found, field) = fit(&target.shape, probe, target.pointed, &target.name);
    let refusal = || Refusal {
        function,
        site: reach.site,
        text: refusal(function, reach, &target, &field, found),
    };
    match found {
        Fit::Exact => {
            report.fitting += 1;
            if reach.signed.is_some() {
                verdicts.signs.entry(field).or_default().kept += 1;
            }
        }
        Fit::Unnamed => report.unnamed += 1,
        Fit::Unfollowed => report.unfollowed += 1,
        Fit::Sign => {
            let refusal = refusal();
            verdicts
                .signs
                .entry(field)
                .or_default()
                .contrary
                .push(refusal);
        }
        Fit::Straddles | Fit::Outside => verdicts.refused.push(refusal()),
    }
}

fn refusal(
    (module, address): Key,
    reach: &Reach,
    target: &Target,
    field: &str,
    found: Fit,
) -> String {
    let action = if reach.writes { "store" } else { "load" };
    let (site, width) = (reach.site, reach.width);
    let (name, offset) = (&target.name, target.offset);
    format!(
        "{module} {address:#010x} at {site:#010x}: the {action} of {width} bytes at {offset:#x} of {name}, {field}, {found}"
    )
}

fn target(tree: &Tree, function: Key, reach: &Reach) -> Option<Target> {
    let through = |name: String, object: usize, shape: &Shape| {
        let shape = tree.objects.get(object)?.pointed(shape)?;
        Some(Target {
            name,
            shape,
            offset: reach.offset.into(),
            pointed: true,
        })
    };
    match reach.base {
        Base::Fixed(place) => {
            let module = place.module?;
            let exact = place.address.wrapping_add_signed(reach.offset);
            let over = tree.variable_over(module, place.address);
            let (start, typed) = over.or_else(|| tree.variable_over(module, exact))?;
            Some(Target {
                name: typed.name.clone(),
                shape: typed.shape.clone(),
                offset: i64::from(place.address) + i64::from(reach.offset) - i64::from(start),
                pointed: false,
            })
        }
        Base::Loaded(place) => {
            let (start, typed) = tree.variable_over(place.module?, place.address)?;
            let pointer = leaf(&typed.shape, place.address - start)?;
            through(format!("*{}", typed.name), typed.object, pointer)
        }
        Base::Argument(word) => {
            let typed = tree.functions.get(&function)?;
            let parameter = parameter(&typed.shape, word)?;
            through(format!("{word} of {}", typed.name), typed.object, parameter)
        }
        Base::Result(callee) => {
            let callee = callee?;
            let typed = tree.functions.get(&(callee.module?, callee.address))?;
            let result = &typed.shape.result;
            through(
                format!("the result of {}", typed.name),
                typed.object,
                result,
            )
        }
        Base::Unknown => None,
    }
}

fn leaf(shape: &Shape, offset: u32) -> Option<&Shape> {
    match shape {
        Shape::Nothing => None,
        Shape::Scalar { .. } | Shape::Pointer(_) => (offset == 0).then_some(shape),
        Shape::Array { item, .. } => leaf(item, offset.checked_rem(item.size()?)?),
        Shape::Group { members, .. } => members.iter().find_map(|member| {
            let inner = offset.checked_sub(member.offset)?;
            let over = member.shape.size().is_none_or(|size| inner < size);
            over.then(|| leaf(&member.shape, inner))?
        }),
    }
}

fn parameter(signature: &Signature, word: Word) -> Option<&Shape> {
    let hidden = matches!(signature.result, Shape::Group { size, .. } if size > WORD);
    let mut next = usize::from(hidden);
    let wanted = match word {
        Word::Register(register) => usize::from(register),
        Word::Stack(index) => REGISTERS.checked_add(usize::try_from(index).ok()?)?,
    };
    for shape in &signature.parameters {
        let size = shape.size()?;
        if matches!(shape, Shape::Scalar { size: 8, .. }) {
            next = next.next_multiple_of(2);
        }
        if next == wanted {
            return Some(shape);
        }
        next += usize::try_from(size.div_ceil(WORD)).ok()?;
    }
    None
}
