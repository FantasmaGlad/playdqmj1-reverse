use std::collections::BTreeMap;

use super::Refusals;
use super::functions::{contains, function_over};
use crate::facts::{Facts, read_address};
use crate::image::Module;
use crate::json::Value;

#[derive(Debug, Default)]
pub struct Book {
    names: BTreeMap<String, Module>,
}

impl Book {
    pub fn len(&self) -> usize {
        self.names.len()
    }

    pub fn check(&mut self, facts: &Facts, notes: &Value, refusals: &mut Refusals) {
        let module = facts.module;
        if notes.get("module").and_then(Value::as_text) != Some(module.name()) {
            refusals.add(module, "notes.json describes another module");
        }
        let mut before = None;
        for note in notes
            .get("entries")
            .and_then(Value::as_list)
            .unwrap_or_default()
        {
            let text = |name| note.get(name).and_then(Value::as_text).unwrap_or_default();
            let (id, kind) = (text("id"), text("kind"));
            let Some(address) = note.get("address").and_then(read_address) else {
                refusals.add(module, format!("note {id} has no address"));
                continue;
            };
            if before.is_some_and(|before| before >= address) {
                refusals.add(module, format!("note {id}: {address:#010x} is not sorted"));
            }
            before = Some(address);
            if !is_real(facts, address, kind) {
                refusals.add(
                    module,
                    format!("note {id}: {address:#010x} is not the place of a {kind}"),
                );
            }
            if is_default_name(id) {
                refusals.add(
                    module,
                    format!("note {id} takes the name of an unnamed entry"),
                );
            }
            if let Some(owner) = self.names.insert(id.to_owned(), module) {
                refusals.add(
                    module,
                    format!("note {id} already names an entry of {owner}"),
                );
            }
        }
    }
}

fn is_real(facts: &Facts, address: u32, kind: &str) -> bool {
    let start = function_over(facts, address).map(|function| function.span.address);
    if matches!(kind, "function" | "rule") {
        return start == Some(address);
    }
    let end = facts.image.end();
    let is_zeroed = (end..end.saturating_add(facts.zeroed)).contains(&address);
    let is_data = facts.data.iter().any(|span| contains(*span, address));
    is_data || (is_zeroed && kind != "table")
}

fn is_default_name(id: &str) -> bool {
    Module::ALL.iter().any(|module| {
        let prefix = module.name().replace('-', "_");
        let address = id
            .strip_prefix(prefix.as_str())
            .and_then(|rest| rest.strip_prefix('_'));
        address.is_some_and(|digits| {
            digits.len() == 8 && digits.chars().all(|digit| digit.is_ascii_hexdigit())
        })
    })
}
