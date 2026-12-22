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
            } else if first.is_ascii_alphanumeric() || first == '_' {
                allowed = vec![(first, first)];
                rest = rest.get(1..)?;
            } else {
                return None;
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
        if characters.next_if_eq(&'-').is_some() {
            found.push((low, characters.next()?));
        } else {
            found.push((low, low));
        }
    }
    (!found.is_empty()).then_some(found)
}

fn repetition(rest: &str) -> Option<(usize, usize, &str)> {
    let Some(after) = rest.strip_prefix('{') else {
        return Some((1, 1, rest));
    };
    let (counts, after) = after.split_once('}')?;
    let (least, most) = counts.split_once(',').unwrap_or((counts, counts));
    Some((least.parse().ok()?, most.parse().ok()?, after))
}
