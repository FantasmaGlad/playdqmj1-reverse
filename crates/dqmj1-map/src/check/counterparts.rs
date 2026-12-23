use std::collections::BTreeMap;

use super::Refusals;
use crate::facts::Facts;

pub fn check(facts: &Facts, refusals: &mut Refusals) {
    let mut shared: BTreeMap<&str, usize> = BTreeMap::new();
    for function in &facts.functions {
        *shared.entry(&function.signature).or_default() += 1;
    }
    let mut owners = BTreeMap::new();
    for function in &facts.functions {
        let start = function.span.address;
        let mut refuse = |reason: String| {
            refusals.add(facts.module, format!("{start:#010x}: {reason}"));
        };
        for (region, found) in &function.regions {
            if found.signature != function.signature || found.size != function.span.size {
                refuse(format!("its {region} counterpart is another function"));
            }
            if shared.get(function.signature.as_str()) != Some(&1) {
                refuse(format!(
                    "it has a {region} counterpart and shares its signature"
                ));
            }
            let address = found.address;
            if !address.is_multiple_of(function.mode.alignment()) {
                refuse(format!("{region} {address:#010x} is not aligned"));
            }
            if let Some(owner) = owners.insert((region, address), start) {
                refuse(format!(
                    "{region} {address:#010x} is already the counterpart of {owner:#010x}"
                ));
            }
        }
    }
}
