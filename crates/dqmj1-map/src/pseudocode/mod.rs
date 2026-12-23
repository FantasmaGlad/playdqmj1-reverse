mod raw;
mod text;
mod vocabulary;

use std::collections::BTreeMap;
use std::fmt::Write;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

use self::raw::Raw;
use self::text::publishable;
use self::vocabulary::Vocabulary;
use crate::MapError;
use crate::check::{Refusals, check_facts};
use crate::facts::Facts;
use crate::files::{read_text, write};
use crate::image::Module;

pub fn write_pseudocode(map: &Path, out: &Path, files: &[PathBuf]) -> Result<String, MapError> {
    let checked = check_facts(map)?;
    let mut refusals = Refusals::default();
    let mut chosen = BTreeMap::new();
    let vocabulary = Vocabulary::new()?;
    for path in files {
        let raw = match Raw::read(&read_text(path)?) {
            Ok(raw) => raw,
            Err(reason) => {
                refusals.add(path.display(), reason);
                continue;
            }
        };
        let module = raw.module;
        require_empty(&out.join(module.name()), module, &mut refusals)?;
        let Some(facts) = checked.charted.get(&module) else {
            refusals.add(module, "not in the map");
            continue;
        };
        let judge = |address, found: Result<String, String>| {
            let found = checked.is_game(module, address).then_some(found)?;
            let text = found.map_err(|reason| format!("not decompiled, {reason}"));
            Some(text.and_then(|text| publishable(&vocabulary, address, &text)))
        };
        let texts = choose(facts, raw, judge, &mut refusals);
        if chosen.insert(module, texts).is_some() {
            refusals.add(module, "two files describe it");
        }
    }
    refusals.into_result()?;
    let mut report = String::new();
    for (module, texts) in chosen {
        for (address, text) in &texts {
            let path = out.join(module.name()).join(format!("{address:#010x}.c"));
            write(&path, text.as_bytes())?;
        }
        let line = writeln!(
            report,
            "status=OK module={module} functions={}",
            texts.len()
        );
        line.map_err(|_| MapError::Refused(vec!["the report is too large".to_owned()]))?;
    }
    Ok(report)
}

fn require_empty(
    directory: &Path,
    module: Module,
    refusals: &mut Refusals,
) -> Result<(), MapError> {
    match fs::read_dir(directory) {
        Ok(mut entries) => {
            if entries.next().is_some() {
                let reason = format!("{} is not empty", directory.display());
                refusals.add(module, reason);
            }
            Ok(())
        }
        Err(cause) if cause.kind() == io::ErrorKind::NotFound => Ok(()),
        Err(cause) => Err(MapError::at(directory)(cause)),
    }
}

fn choose(
    facts: &Facts,
    mut raw: Raw,
    judge: impl Fn(u32, Result<String, String>) -> Option<Result<String, String>>,
    refusals: &mut Refusals,
) -> BTreeMap<u32, String> {
    let mut texts = BTreeMap::new();
    let mut refuse = |address: u32, reason: &str| {
        refusals.add(facts.module, format!("{address:#010x}: {reason}"));
    };
    for function in &facts.functions {
        let address = function.span.address;
        let Some(found) = raw.functions.remove(&address) else {
            refuse(address, "the file does not hold it");
            continue;
        };
        let Some(judged) = judge(address, found) else {
            continue;
        };
        match judged {
            Ok(text) => {
                texts.insert(address, text);
            }
            Err(reason) => refuse(address, &reason),
        }
    }
    for address in raw.functions.keys() {
        refuse(*address, "the map holds no such function");
    }
    if texts.is_empty() {
        refusals.add(facts.module, "no function of the game");
    }
    texts
}
