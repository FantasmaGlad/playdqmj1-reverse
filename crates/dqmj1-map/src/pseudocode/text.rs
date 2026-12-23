const HEADER: &str = "#pragma pseudocode raw\n\n";
const TEXTS: [&str; 5] = ["\"", "'", "\\", "/*", "//"];
const UNLOADED: &str = "halt_baddata";

pub fn publishable(text: &str) -> Result<String, &'static str> {
    let text = numbered(text);
    if text.trim().is_empty() {
        return Err("its pseudocode is empty");
    }
    if text.contains(UNLOADED) {
        return Err("it runs into code that is not loaded");
    }
    if !text.is_ascii() || TEXTS.iter().any(|mark| text.contains(mark)) {
        return Err("a text or a comment remains");
    }
    Ok(format!("{HEADER}{}\n", text.trim()))
}

fn numbered(text: &str) -> String {
    let mut parts = Vec::new();
    let mut rest = text;
    while let Some((before, after)) = rest.split_once('\'') {
        parts.push(before.to_owned());
        if let Some((value, after)) = character(after) {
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
