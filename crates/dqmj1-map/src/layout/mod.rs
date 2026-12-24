mod copies;
mod elf;
mod entries;
mod fit;
mod join;
mod justified;
mod report;
mod target;
mod tree;
mod types;

use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

pub use self::report::{Conversion, Report, Tally};

use self::copies::is_copy;
use self::fit::{Fit, Probe, fit};
use self::justified::Excuse;
use self::target::{Target, target};
use self::tree::Tree;
use crate::MapError;
use crate::check::{Key, check, check_facts, read_accesses, read_flows};
use crate::facts::Place;
use crate::flow::{Base, Reach};
use crate::image::Module;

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
    field: String,
    motive: &'static str,
    text: String,
}

pub fn compare(map: &Path, root: &Path, objects: &Path) -> Result<Report, MapError> {
    check(map)?;
    let charted = check_facts(map)?.charted;
    let tree = Tree::read(root, objects, &charted)?;
    let excuses = justified::read(root)?;
    let (accesses, flows) = (read_accesses(map)?, read_flows(map)?);
    let mut verdicts = Verdicts::default();
    verdicts.report.undeclared.clone_from(&tree.undeclared);
    let mut sites: BTreeSet<(Key, u32)> = BTreeSet::new();
    for (module, flow) in accesses.iter().zip(&flows) {
        for (function, flow) in module.functions.iter().zip(&flow.functions) {
            let owner = (module.module, function.address);
            let accesses = &function.accesses;
            for reach in accesses {
                sites.insert((owner, reach.site));
                let target = target(&tree, owner, flow, reach);
                judge(&tree, owner, accesses, reach, target, &mut verdicts);
            }
        }
    }
    let mut refused = settle_signs(&mut verdicts);
    let mut report = verdicts.report;
    for excuse in &excuses {
        if let Err(reason) = pardon(&tree, excuse, &sites, &mut refused, &mut report) {
            let (file, line) = (justified::FILE, excuse.line);
            let reason = format!("{file}: line {line}: {reason}");
            report.refused.push(reason);
        }
    }
    refused.sort();
    for refusal in refused {
        report.owner(&refusal.field).refused += 1;
        report.refused.push(refusal.text);
    }
    Ok(report)
}

fn settle_signs(verdicts: &mut Verdicts) -> Vec<Refusal> {
    let mut refused = std::mem::take(&mut verdicts.refused);
    for (field, signs) in std::mem::take(&mut verdicts.signs) {
        let (kept, contrary) = (signs.kept, signs.contrary.len());
        if contrary == 0 {
            continue;
        }
        if contrary >= kept {
            refused.extend(signs.contrary);
            continue;
        }
        verdicts.report.owner(&field).converted += contrary;
        verdicts.report.conversions.push(Conversion {
            field,
            kept,
            contrary,
        });
    }
    refused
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
    let there = |refusal: &&Refusal| (refusal.function, refusal.site) == (function, site);
    let known: BTreeSet<String> = refused
        .iter()
        .filter(there)
        .map(|refusal| format!("{} {}", refusal.field, refusal.motive))
        .collect();
    let said = format!("{} {}", excuse.field, excuse.motive);
    if known.is_empty() {
        return Err(format!("the access {site:#010x} of {name} needs no excuse"));
    }
    if !known.contains(&said) {
        let known = known.into_iter().collect::<Vec<_>>().join(" and ");
        return Err(format!(
            "the access {site:#010x} of {name} is refused for {known}, not for {said}"
        ));
    }
    let aimed = |refusal: &Refusal| {
        there(&refusal) && refusal.field == excuse.field && refusal.motive == excuse.motive
    };
    let (pardoned, kept): (Vec<Refusal>, _) = refused.drain(..).partition(aimed);
    *refused = kept;
    for refusal in pardoned {
        report.owner(&refusal.field).excused += 1;
        let line = format!("{}, excused: {}", refusal.text, excuse.proof);
        report.excused.push(line);
    }
    Ok(())
}

fn judge(
    tree: &Tree,
    function: Key,
    accesses: &[Reach],
    reach: &Reach,
    target: Target,
    verdicts: &mut Verdicts,
) {
    let report = &mut verdicts.report;
    let (found, field, offset) = match target {
        Target::Untyped => {
            let base = base_name(function, reach.base);
            *report.untyped.entry(base).or_default() += 1;
            return;
        }
        Target::NoPointer(field) => (Fit::Pointer, field, reach.offset.into()),
        Target::Typed(aim) => {
            let probe = Probe {
                offset: aim.offset,
                steps: reach.steps.clone(),
                width: reach.width,
                signed: reach.signed,
                copies: is_copy(accesses, reach),
                skips: false,
            };
            let (found, field) = fit(&aim.shape, probe, aim.pointed, &aim.name);
            (found, field, aim.offset)
        }
    };
    let refusal = |field: String| refusal(function, reach, offset, field, found);
    match found {
        Fit::Exact | Fit::Skipping => {
            let tally = report.owner(&field);
            tally.fitting += usize::from(found == Fit::Exact);
            tally.skipping += usize::from(found == Fit::Skipping);
            if reach.signed.is_some() {
                verdicts.signs.entry(field).or_default().kept += 1;
            }
        }
        Fit::Unnamed => report.owner(&field).unnamed += 1,
        Fit::Loose if !tree.written.contains(&function) => report.owner(&field).unnamed += 1,
        Fit::Unfollowed => report.owner(&field).unfollowed += 1,
        Fit::Sign => {
            let signs = verdicts.signs.entry(field.clone()).or_default();
            signs.contrary.push(refusal(field));
        }
        _ => verdicts.refused.push(refusal(field)),
    }
}

fn refusal(function: Key, reach: &Reach, offset: i64, field: String, found: Fit) -> Refusal {
    let ((module, address), site, motive) = (function, reach.site, found.motive());
    let action = if reach.writes { "store" } else { "load" };
    let width = reach.width;
    let text = format!(
        "{module} {address:#010x} at {site:#010x}: {field} {motive}: the {action} of {width} bytes at {offset:#x} {found}"
    );
    Refusal {
        function,
        site,
        field,
        motive,
        text,
    }
}

fn base_name((module, address): Key, base: Base) -> String {
    let named = |place: Place| {
        let module = place.module.map_or("shared", Module::name);
        format!("{module} {:#010x}", place.address)
    };
    match base {
        Base::Fixed(place) => named(place),
        Base::Loaded(place) => format!("pointer at {}", named(place)),
        Base::Argument(word) => format!("{word} of {module} {address:#010x}"),
        Base::Result(Some(place)) => format!("result of {}", named(place)),
        Base::Result(None) => "result of an unknown function".to_owned(),
        Base::Unknown => "unknown".to_owned(),
    }
}
