use super::vocabulary::Vocabulary;

const HEADER: &str = "#pragma pseudocode raw\n\n";
const TEXTS: [&str; 5] = ["\"", "'", "\\", "/*", "//"];
const UNLOADED: &str = "halt_baddata";

pub fn publishable(vocabulary: &Vocabulary, address: u32, text: &str) -> Result<String, String> {
    let text = numbered(text);
    let text = text.trim();
    if text.is_empty() {
        return Err("its pseudocode is empty".to_owned());
    }
    if text.contains(UNLOADED) {
        return Err("it runs into code that is not loaded".to_owned());
    }
    if !text.is_ascii() || TEXTS.iter().any(|mark| text.contains(mark)) {
        return Err("a text or a comment remains".to_owned());
    }
    if let Some(unknown) = vocabulary.unknown(text) {
        return Err(format!("{unknown:?} is not in the words of the export"));
    }
    if holds_a_table(text) {
        return Err("a table of values remains".to_owned());
    }
    if !defines_alone(text, &format!("FUN_{address:08x}")) {
        return Err("its pseudocode is not that of one function at this address".to_owned());
    }
    Ok(format!("{HEADER}{text}\n"))
}

fn holds_a_table(text: &str) -> bool {
    text.match_indices('}').any(|(offset, _)| {
        let before = text.get(..offset).unwrap_or_default().trim_end();
        !before.ends_with([';', ':', '{', '}'])
    })
}

fn defines_alone(text: &str, name: &str) -> bool {
    let Some((head, _)) = text.split_once('{') else {
        return false;
    };
    let names_it = head.split_once(name).is_some_and(|(kind, parameters)| {
        kind.ends_with([' ', '\n'])
            && parameters.starts_with('(')
            && parameters.trim_end().ends_with(')')
            && !parameters.contains("FUN_")
    });
    names_it && !head.contains(';') && closes_at_its_end(text)
}

fn closes_at_its_end(text: &str) -> bool {
    let mut depth = 0_usize;
    for (offset, brace) in text.match_indices(['{', '}']) {
        if brace == "{" {
            depth += 1;
        } else if depth == 1 {
            return offset + 1 == text.len();
        } else {
            depth = depth.saturating_sub(1);
        }
    }
    false
}

fn numbered(text: &str) -> String {
    let mut parts = Vec::new();
    let mut rest = text;
    while let Some((before, after)) = rest.split_once('\'') {
        parts.push(before.to_owned());
        let prefixed = before.ends_with(|letter: char| letter.is_ascii_alphanumeric());
        let found = character(after).filter(|_| !prefixed);
        if let Some((value, after)) = found {
            parts.push(format!("{value:#04x}"));
            rest = after;
        } else {
            parts.push("'".to_owned());
            rest = after;
        }
    }
    parts.concat() + rest
}

fn character(text: &str) -> Option<(u8, &str)> {
    let (first, after) = text.split_at_checked(1)?;
    let (value, after) = if first == "\\" {
        escaped(after)?
    } else {
        (*first.as_bytes().first()?, after)
    };
    Some((value, after.strip_prefix('\'')?))
}

fn escaped(text: &str) -> Option<(u8, &str)> {
    let (letter, after) = text.split_at_checked(1)?;
    let value = match letter {
        "x" => {
            let (digits, after) = after.split_at_checked(2)?;
            return Some((u8::from_str_radix(digits, 16).ok()?, after));
        }
        "0" => 0,
        "a" => 7,
        "b" => 8,
        "t" => 9,
        "n" => 10,
        "v" => 11,
        "f" => 12,
        "r" => 13,
        _ => *letter.as_bytes().first()?,
    };
    Some((value, after))
}
