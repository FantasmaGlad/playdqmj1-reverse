use std::collections::BTreeMap;

use crate::image::Module;

const MARK: &str = "@ ";

#[derive(Debug, PartialEq, Eq)]
pub struct Raw {
    pub module: Module,
    pub functions: BTreeMap<u32, Result<String, String>>,
}

impl Raw {
    pub fn read(text: &str) -> Result<Self, String> {
        let mut blocks = blocks(text)?.into_iter();
        let module = blocks.next().and_then(|(mark, _)| {
            let name = mark.strip_prefix("module ")?;
            Module::named(name)
        });
        let module = module.ok_or("its first line names no module")?;
        if blocks.next_back() != Some(("end", String::new())) {
            return Err("its last line is not the end".to_owned());
        }
        let mut functions = BTreeMap::new();
        let mut last = None;
        for (mark, text) in blocks {
            if let Some(address) = mark.strip_prefix("function 0x") {
                let digits = address.bytes().all(|digit| digit.is_ascii_hexdigit());
                let read = u32::from_str_radix(address, 16).ok().filter(|_| digits);
                let address = read.ok_or_else(|| format!("{address} is not an address"))?;
                if functions.insert(address, Ok(text)).is_some() {
                    return Err(format!("{address:#010x} is there twice"));
                }
                last = Some(address);
            } else if let (Some(reason), Some(address)) = (mark.strip_prefix("failed "), last) {
                functions.insert(address, Err(reason.to_owned()));
            } else {
                return Err(format!("unexpected line {mark:?}"));
            }
        }
        Ok(Self { module, functions })
    }
}

fn blocks(text: &str) -> Result<Vec<(&str, String)>, String> {
    let mut blocks: Vec<(&str, String)> = Vec::new();
    for line in text.lines() {
        if let Some(mark) = line.strip_prefix(MARK) {
            blocks.push((mark, String::new()));
        } else {
            let (_, text) = blocks.last_mut().ok_or("its first line names no module")?;
            text.push_str(line);
            text.push('\n');
        }
    }
    Ok(blocks)
}
