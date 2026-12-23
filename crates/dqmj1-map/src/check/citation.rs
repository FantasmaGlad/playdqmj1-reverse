use crate::facts::Place;
use crate::image::Module;

const DIGITS: usize = 8;
const PREFIX: &str = "0x";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Citation {
    pub sentence: String,
    pub places: Vec<Place>,
}

pub fn cite(text: &str) -> Citation {
    let mut sentence = String::new();
    let mut places = Vec::new();
    let mut parts = text.split(PREFIX);
    sentence.push_str(parts.next().unwrap_or_default());
    for part in parts {
        let digits = part.get(..DIGITS).filter(|digits| {
            let more = part.as_bytes().get(DIGITS);
            digits.bytes().all(|digit| digit.is_ascii_hexdigit())
                && !more.is_some_and(u8::is_ascii_alphanumeric)
        });
        let Some(address) = digits.and_then(|digits| u32::from_str_radix(digits, 16).ok()) else {
            sentence.push_str(PREFIX);
            sentence.push_str(part);
            continue;
        };
        let module = Module::ALL
            .into_iter()
            .find(|module| ends_with_name(&sentence, module.name()));
        if let Some(module) = module {
            sentence.truncate(sentence.len() - module.name().len() - 1);
        }
        sentence.push('@');
        sentence.push_str(part.get(DIGITS..).unwrap_or_default());
        places.push(Place { module, address });
    }
    Citation { sentence, places }
}

fn ends_with_name(sentence: &str, name: &str) -> bool {
    let before = sentence
        .strip_suffix(' ')
        .and_then(|rest| rest.strip_suffix(name));
    before.is_some_and(|before| before.is_empty() || before.ends_with(' '))
}
