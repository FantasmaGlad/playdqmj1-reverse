use crate::facts::Place;
use crate::image::Module;

const DIGITS: usize = 8;
const PREFIX: &str = "0x";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Citation {
    pub sentence: String,
    pub places: Vec<Place>,
}

pub fn cite(text: &str) -> Result<Citation, String> {
    let mut parts = text.split(PREFIX);
    let mut sentence = parts.next().unwrap_or_default().to_owned();
    let mut places = Vec::new();
    for part in parts {
        let end = part.find(|letter: char| !letter.is_ascii_alphanumeric());
        let (digits, after) = part.split_at(end.unwrap_or(part.len()));
        if digits.len() < DIGITS {
            sentence.push_str(PREFIX);
            sentence.push_str(part);
            continue;
        }
        let address = Some(digits).filter(|digits| digits.len() == DIGITS);
        let address = address
            .and_then(|digits| u32::from_str_radix(digits, 16).ok())
            .ok_or_else(|| format!("it cites {PREFIX}{digits}, which is no address"))?;
        let module = Module::ALL
            .into_iter()
            .find(|module| ends_with_name(&sentence, module.name()));
        if let Some(module) = module {
            sentence.truncate(sentence.len() - module.name().len() - 1);
        }
        sentence.push('@');
        sentence.push_str(after);
        places.push(Place { module, address });
    }
    Ok(Citation { sentence, places })
}

fn ends_with_name(sentence: &str, name: &str) -> bool {
    let before = sentence
        .strip_suffix(' ')
        .and_then(|rest| rest.strip_suffix(name));
    before.is_some_and(|before| before.is_empty() || before.ends_with(' '))
}
