#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Pattern {
    parts: Vec<Part>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct Part {
    allowed: Vec<(char, char)>,
    least: usize,
    most: usize,
}

impl Pattern {
    pub fn parse(source: &str) -> Option<Self> {
        let mut rest = source.strip_prefix('^')?.strip_suffix('$')?;
        let mut parts = Vec::new();
        while let Some(first) = rest.chars().next() {
            let allowed;
            if first == '[' {
                let (class, after) = rest.get(1..)?.split_once(']')?;
                allowed = ranges(class)?;
                rest = after;
            } else {
                let (literal, after) = literal(rest)?;
                allowed = vec![(literal, literal)];
                rest = after;
            }
            let (least, most, after) = repetition(rest)?;
            rest = after;
            parts.push(Part {
                allowed,
                least,
                most,
            });
        }
        Some(Self { parts })
    }

    pub fn accepts(&self, text: &str) -> bool {
        let characters: Vec<char> = text.chars().collect();
        accepts(&self.parts, &characters)
    }
}

fn accepts(parts: &[Part], text: &[char]) -> bool {
    let Some((part, others)) = parts.split_first() else {
        return text.is_empty();
    };
    let fits = |character: &&char| {
        part.allowed
            .iter()
            .any(|(low, high)| (low..=high).contains(character))
    };
    let run = text.iter().take(part.most).take_while(fits).count();
    (part.least..=run)
        .rev()
        .any(|taken| text.get(taken..).is_some_and(|rest| accepts(others, rest)))
}

fn ranges(class: &str) -> Option<Vec<(char, char)>> {
    let mut found = Vec::new();
    let mut characters = class.chars().peekable();
    while let Some(low) = characters.next() {
        if low == '^' || low == '\\' {
            return None;
        }
        let ranged = characters.next_if_eq(&'-').is_some();
        match characters.next_if(|_| ranged) {
            Some(high) => found.push((low, high)),
            None if ranged => found.extend([(low, low), ('-', '-')]),
            None => found.push((low, low)),
        }
    }
    (!found.is_empty()).then_some(found)
}

fn literal(rest: &str) -> Option<(char, &str)> {
    if let Some(escaped) = rest.strip_prefix('\\') {
        return Some(('.', escaped.strip_prefix('.')?));
    }
    let first = rest.chars().next()?;
    let plain = first.is_ascii_alphanumeric() || matches!(first, '_' | '/' | ':');
    plain.then_some((first, rest.get(1..)?))
}

fn repetition(rest: &str) -> Option<(usize, usize, &str)> {
    if let Some(after) = rest.strip_prefix('+') {
        return Some((1, usize::MAX, after));
    }
    let Some(after) = rest.strip_prefix('{') else {
        return Some((1, 1, rest));
    };
    let (counts, after) = after.split_once('}')?;
    let (least, most) = counts.split_once(',').unwrap_or((counts, counts));
    Some((least.parse().ok()?, most.parse().ok()?, after))
}
