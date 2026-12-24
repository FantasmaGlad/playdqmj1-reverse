use dqmj1_map::json::{Value, inline, one_entry_per_line};

use crate::chart::Place;
use crate::hybrid::Installed;
use crate::memory::Change;

const SCHEMA: u64 = 1;
pub const OPENING: &[u8] = b"{\n  \"schema\": 1,\n  \"rom\": \"";

#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct Report(Vec<(String, Value)>);

impl Report {
    pub fn new(status: &str, action: &str) -> Self {
        Self::default()
            .text("status", status)
            .text("action", action)
    }

    #[must_use]
    pub fn text(self, name: &str, text: impl Into<String>) -> Self {
        self.value(name, Value::text(text))
    }

    #[must_use]
    pub fn count(self, name: &str, count: impl TryInto<u64>) -> Self {
        self.value(name, Value::Number(count.try_into().unwrap_or(u64::MAX)))
    }

    #[must_use]
    pub fn places(self, name: &str, places: &[Place]) -> Self {
        let places = places
            .iter()
            .map(|(module, address)| format!("{module}/{address:#010x}"));
        self.names(name, places)
    }

    #[must_use]
    pub fn names(self, name: &str, names: impl IntoIterator<Item = String>) -> Self {
        self.value(
            name,
            Value::List(names.into_iter().map(Value::Text).collect()),
        )
    }

    fn value(mut self, name: &str, value: Value) -> Self {
        self.0.push((name.to_owned(), value));
        self
    }

    pub fn print(&self, as_json: bool) -> String {
        if as_json {
            return format!("{}\n", inline(&Value::Object(self.0.clone())));
        }
        let shown = self.0.iter().map(|(name, value)| match value {
            Value::Text(text) => format!("{name}={text}"),
            Value::Number(number) => format!("{name}={number}"),
            Value::List(items) => {
                let items: Vec<&str> = items.iter().filter_map(Value::as_text).collect();
                format!(
                    "{name}={}",
                    if items.is_empty() {
                        "none".to_owned()
                    } else {
                        items.join(",")
                    }
                )
            }
            other => format!("{name}={}", inline(other)),
        });
        shown.collect::<Vec<_>>().join("\n") + "\n"
    }
}

fn address(value: u32) -> Value {
    Value::Text(format!("{value:#010x}"))
}

pub fn description(rom: &str, built: &str, functions: &[Installed], writes: &[Change]) -> String {
    let functions = functions.iter().map(|function| {
        let (module, start) = function.place;
        Value::object([
            ("module", Value::text(module.name())),
            ("address", address(start)),
            ("name", Value::text(&function.name)),
            ("placed", address(function.placed)),
            ("entry", address(function.entry)),
            ("counter", function.counter.map_or(Value::Null, address)),
            ("written", Value::Bool(function.written)),
        ])
    });
    let writes = writes.iter().map(|change| {
        Value::object([
            ("module", Value::text(change.module.name())),
            ("address", address(change.address)),
            (
                "bytes",
                Value::Text(crate::cartridge::hexadecimal(&change.bytes)),
            ),
        ])
    });
    one_entry_per_line(&Value::object([
        ("schema", Value::Number(SCHEMA)),
        ("rom", Value::text(rom)),
        ("built", Value::text(built)),
        ("functions", Value::List(functions.collect())),
        ("writes", Value::List(writes.collect())),
    ]))
}
