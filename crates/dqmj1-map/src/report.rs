use std::collections::BTreeMap;
use std::fmt::Write;

use crate::MapError;
use crate::compare::{Cause, Difference};
use crate::decode::{Access, Mode};
use crate::facts::{Facts, PairCounts, Span};
use crate::image::Module;
use crate::survey::{Evidence, Survey, Territory};
use crate::trace::Origin;

pub fn counts(survey: &Survey<'_>, facts: &[Facts]) -> String {
    let territories = survey.territories.iter();
    let lines = territories.zip(facts).map(|(territory, facts)| {
        let total = |spans: &[Span]| spans.iter().map(|span| u64::from(span.size)).sum::<u64>();
        let functions = facts.functions.iter();
        let code: u64 = functions
            .map(|function| u64::from(function.span.size))
            .sum();
        let mut words = vec![
            facts.module.to_string(),
            format!("functions={}", facts.functions.len()),
            format!("code={code}"),
            format!("data={}", total(&facts.data)),
            format!("unattributed={}", total(&facts.unattributed)),
            format!("unreached={}", unreached(territory)),
        ];
        words.extend(Evidence::ALL.map(|evidence| {
            let functions = territory.functions.values();
            let count = functions.filter(|function| function.evidence == evidence);
            format!("{}={}", evidence.name(), count.count())
        }));
        let unfollowed =
            [(Access::Load, "loads"), (Access::Store, "stores")].map(|(access, name)| {
                format!(
                    "{} {name} {}\n",
                    facts.module,
                    unfollowed(territory, access)
                )
            });
        words.join(" ") + "\n" + &unfollowed.concat()
    });
    lines.collect()
}

fn unfollowed(territory: &Territory<'_>, access: Access) -> String {
    let words = Origin::UNFOLLOWED.map(|origin| {
        let functions = territory.functions.values();
        let found = functions.flat_map(|function| &function.references.unfollowed);
        let sites = found.filter(|found| (found.0, found.1) == (access, origin));
        format!("through_{}={}", origin.name(), sites.count())
    });
    words.join(" ")
}

fn unreached(territory: &Territory<'_>) -> u32 {
    let functions = territory.functions.values();
    let holes = functions.flat_map(|function| function.body.holes());
    holes.map(|(start, end)| end - start).sum()
}

pub fn differences(differences: &[Difference]) -> String {
    let mut counts: BTreeMap<(Module, Cause), usize> = BTreeMap::new();
    let mut lines = Vec::new();
    for Difference {
        module,
        cause,
        address,
        detail,
    } in differences
    {
        *counts.entry((*module, *cause)).or_default() += 1;
        if *cause != Cause::Same {
            lines.push(format!(
                "{module} {address:#010x} {}: {detail}",
                cause.name()
            ));
        }
    }
    let counts = counts.into_iter();
    lines.extend(
        counts.map(|((module, cause), count)| format!("{count} {module} {}", cause.name())),
    );
    lines.join("\n") + "\n"
}

pub fn pairs(counts: &[PairCounts]) -> String {
    let lines = counts.iter().map(|counts| {
        let PairCounts {
            module,
            single,
            several,
            contradicted,
            absent,
        } = counts;
        format!(
            "{module} jpn single={single} several={several} contradicted={contradicted} absent={absent}\n"
        )
    });
    lines.collect()
}

pub fn instructions(survey: &Survey<'_>, module: &str) -> Result<String, MapError> {
    let mut territories = survey.territories.iter();
    let territory = territories
        .find(|territory| territory.image.module.name() == module)
        .ok_or_else(|| MapError::Refused(vec![format!("{module} is not a module")]))?;
    let image = &territory.image;
    let mut out = String::new();
    for mode in [Mode::Arm, Mode::Thumb] {
        let step = mode.alignment();
        for address in (image.address..image.end()).step_by(step as usize) {
            let found = image.instruction(mode, address);
            let owner = territory.function_over(address);
            let runs = owner
                .is_some_and(|function| function.body.mode == mode && function.body.runs(address));
            let line = writeln!(
                out,
                "{} {} {address:#010x} {} {} {:04x} {:04x} {:?} | {:?}",
                if runs { "code" } else { "other" },
                mode.name(),
                found.size,
                u8::from(found.conditional),
                found.reads,
                found.writes,
                found.flow,
                found.effect
            );
            line.map_err(|_| MapError::Refused(vec!["the text is too large".to_owned()]))?;
        }
    }
    Ok(out)
}
