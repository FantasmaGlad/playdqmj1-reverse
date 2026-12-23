use std::collections::BTreeSet;

use super::pattern::Pattern;
use super::{Value, inline};

pub const MAX_REFUSALS: usize = 100;
const REFERENCE: &str = "#/$defs/";
const KEYWORDS: [&str; 18] = [
    "$schema",
    "$defs",
    "$ref",
    "title",
    "description",
    "type",
    "const",
    "enum",
    "anyOf",
    "pattern",
    "minLength",
    "maxLength",
    "minimum",
    "items",
    "uniqueItems",
    "properties",
    "required",
    "additionalProperties",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Schema {
    root: Value,
}

impl Schema {
    pub fn new(root: Value) -> Result<Self, String> {
        let schema = Self { root };
        schema.require_supported(&schema.root)?;
        Ok(schema)
    }

    pub fn refusals(&self, document: &Value) -> Vec<String> {
        let mut found = Vec::new();
        self.visit(&self.root, document, "", &mut found);
        found
    }

    fn require_supported(&self, node: &Value) -> Result<(), String> {
        let members = node.as_object().ok_or("a schema is not an object")?;
        for (keyword, value) in members {
            if !KEYWORDS.contains(&keyword.as_str()) {
                return Err(format!("the schema keyword {keyword} is not supported"));
            }
            let supported = match keyword.as_str() {
                "$ref" => self.resolve(value).is_some(),
                "pattern" => value.as_text().and_then(Pattern::parse).is_some(),
                "additionalProperties" => *value == Value::Bool(false),
                _ => true,
            };
            if !supported {
                return Err(format!("{keyword} {} is not supported", inline(value)));
            }
        }
        for child in children(node) {
            self.require_supported(child)?;
        }
        Ok(())
    }

    fn resolve(&self, reference: &Value) -> Option<&Value> {
        let name = reference.as_text()?.strip_prefix(REFERENCE)?;
        self.root.get("$defs")?.get(name)
    }

    fn visit(&self, node: &Value, value: &Value, path: &str, found: &mut Vec<String>) {
        for (keyword, rule) in node.as_object().unwrap_or_default() {
            if found.len() >= MAX_REFUSALS {
                return;
            }
            match keyword.as_str() {
                "$ref" => {
                    if let Some(target) = self.resolve(rule) {
                        self.visit(target, value, path, found);
                    }
                }
                "items" => {
                    for (index, item) in value.as_list().unwrap_or_default().iter().enumerate() {
                        if found.len() >= MAX_REFUSALS {
                            return;
                        }
                        self.visit(rule, item, &format!("{path}/{index}"), found);
                    }
                }
                "properties" => {
                    for (name, member) in value.as_object().unwrap_or_default() {
                        if found.len() >= MAX_REFUSALS {
                            return;
                        }
                        if let Some(child) = rule.get(name) {
                            self.visit(child, member, &format!("{path}/{name}"), found);
                        } else if node.get("additionalProperties").is_some() {
                            found.push(format!("{path}: unknown member {name}"));
                        }
                    }
                }
                "anyOf" if self.fits_one(rule, value, path) => {}
                keyword if keyword != "anyOf" && holds(keyword, rule, value) => {}
                _ => found.push(format!(
                    "{path}: {} breaks {keyword} {}",
                    inline(value),
                    inline(rule)
                )),
            }
        }
    }

    fn fits_one(&self, options: &Value, value: &Value, path: &str) -> bool {
        let options = options.as_list().unwrap_or_default();
        options.iter().any(|option| {
            let mut refusals = Vec::new();
            self.visit(option, value, path, &mut refusals);
            refusals.is_empty()
        })
    }
}

fn children(node: &Value) -> Vec<&Value> {
    let mut found: Vec<&Value> = node.get("items").into_iter().collect();
    for keyword in ["$defs", "properties"] {
        let members = node.get(keyword).and_then(Value::as_object);
        found.extend(members.unwrap_or_default().iter().map(|(_, child)| child));
    }
    found.extend(
        node.get("anyOf")
            .and_then(Value::as_list)
            .unwrap_or_default(),
    );
    found
}

fn holds(keyword: &str, rule: &Value, value: &Value) -> bool {
    let length = value.as_text().map(|text| text.chars().count() as u64);
    match keyword {
        "type" => rule.as_text() == Some(kind(value)),
        "const" => rule == value,
        "enum" => rule.as_list().is_some_and(|list| list.contains(value)),
        "minimum" => value.as_number() >= rule.as_number(),
        "minLength" => length >= rule.as_number(),
        "maxLength" => length <= rule.as_number(),
        "pattern" => {
            let pattern = rule.as_text().and_then(Pattern::parse);
            let text = value.as_text();
            pattern.is_some_and(|pattern| text.is_some_and(|text| pattern.accepts(text)))
        }
        "required" => {
            let mut names = rule.as_list().unwrap_or_default().iter();
            names.all(|name| name.as_text().is_some_and(|name| value.get(name).is_some()))
        }
        "uniqueItems" => {
            let items = value.as_list().unwrap_or_default();
            let distinct: BTreeSet<String> = items.iter().map(inline).collect();
            distinct.len() == items.len()
        }
        _ => true,
    }
}

const fn kind(value: &Value) -> &'static str {
    match value {
        Value::Null => "null",
        Value::Bool(_) => "boolean",
        Value::Number(_) => "integer",
        Value::Text(_) => "string",
        Value::List(_) => "array",
        Value::Object(_) => "object",
    }
}
