use crate::MapError;
use crate::facts::{Facts, address};
use crate::json::Value;

const LOCK: &str = include_str!("../../../Cargo.lock");
const CORE: &str = "name = \"playdqmj1-core\"";
const VERSION: u64 = 1;
const REVISION_DIGITS: usize = 40;
const LOCATED: &str = "located";

pub fn core_revision(lock: &str) -> Option<&str> {
    let packages = lock.split("[[package]]");
    let core = packages
        .into_iter()
        .find(|package| package.lines().any(|line| line == CORE))?;
    let source = core.lines().find(|line| line.starts_with("source = "))?;
    let revision = source.rsplit_once('#')?.1.strip_suffix('"')?;
    let is_revision = revision.len() == REVISION_DIGITS
        && revision.bytes().all(|digit| digit.is_ascii_hexdigit());
    is_revision.then_some(revision)
}

pub fn status<'a>(charted: impl IntoIterator<Item = &'a Facts>) -> Result<Value, MapError> {
    let unknown = || MapError::Refused(vec!["Cargo.lock pins no playdqmj1-core".to_owned()]);
    let revision = core_revision(LOCK).ok_or_else(unknown)?;
    let modules = charted.into_iter();
    let entries = modules.flat_map(|facts| {
        facts.functions.iter().map(|function| {
            Value::object([
                ("module", Value::text(facts.module.name())),
                ("address", address(function.span.address)),
                ("value", Value::text(LOCATED)),
            ])
        })
    });
    Ok(Value::object([
        ("schema", Value::Number(VERSION)),
        ("core_revision", Value::text(revision)),
        ("entries", Value::List(entries.collect())),
    ]))
}
