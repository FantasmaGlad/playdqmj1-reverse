use std::collections::BTreeMap;

use super::functions::{contains, function_over};
use super::ledger::Ledger;
use super::{Charted, Refusals};
use crate::facts::{Facts, read_address};
use crate::image::Module;
use crate::json::Value;

const UNRESOLVED: &str = "unresolved";

#[derive(Debug)]
pub struct Note {
    pub module: Module,
    pub address: u32,
    pub id: String,
    pub kind: String,
    pub origin: String,
    pub evidence: String,
    pub summary: String,
    pub bench: Option<String>,
}

impl Note {
    fn read(module: Module, address: u32, note: &Value) -> Self {
        let text = |value: Option<&Value>| {
            let text = value.and_then(Value::as_text);
            text.unwrap_or_default().to_owned()
        };
        let origin = |name| note.get("origin").and_then(|origin| origin.get(name));
        let bench = note.get("bench").and_then(Value::as_text);
        Self {
            module,
            address,
            id: text(note.get("id")),
            kind: text(note.get("kind")),
            origin: text(origin("value")),
            evidence: text(origin("evidence")),
            summary: text(note.get("summary")),
            bench: bench.map(str::to_owned),
        }
    }
}

#[derive(Debug, Default)]
pub struct Book {
    names: BTreeMap<String, Module>,
    pub notes: Vec<Note>,
}

impl Book {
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
            let Some(address) = note.get("address").and_then(read_address) else {
                refusals.add(module, "a note has no address");
                continue;
            };
            let note = Note::read(module, address, note);
            let (id, kind) = (note.id.as_str(), note.kind.as_str());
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
            if is_reserved(id) && (kind != "function" || id != default_name(module, address)) {
                refusals.add(
                    module,
                    format!("note {id} takes the name of another unnamed entry"),
                );
            }
            if let Some(owner) = self.names.insert(id.to_owned(), module) {
                refusals.add(
                    module,
                    format!("note {id} already names an entry of {owner}"),
                );
            }
            self.notes.push(note);
        }
    }
}

pub fn check_calls(charted: &Charted, ledger: &Ledger<'_>, refusals: &mut Refusals) {
    for facts in charted.values() {
        for function in &facts.functions {
            let from = function.span.address;
            if ledger.may_call_the_game((facts.module, from)) {
                continue;
            }
            for call in &function.calls {
                let Some(target) = call.module else { continue };
                if ledger.is_game((target, call.address)) {
                    refusals.add(
                        facts.module,
                        format!(
                            "{from:#010x}: not of the game, it calls {target} {:#010x} of the game",
                            call.address
                        ),
                    );
                }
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

fn default_name(module: Module, address: u32) -> String {
    format!("{}_{address:08x}", module.name().replace('-', "_"))
}

fn is_reserved(id: &str) -> bool {
    let modules = Module::ALL.iter().map(|module| module.name());
    modules.chain([UNRESOLVED]).any(|name| {
        let address = id
            .strip_prefix(name.replace('-', "_").as_str())
            .and_then(|rest| rest.strip_prefix('_'))
            .map(|rest| rest.strip_prefix("data_").unwrap_or(rest));
        address.is_some_and(|digits| {
            digits.len() == 8 && digits.chars().all(|digit| digit.is_ascii_hexdigit())
        })
    })
}
