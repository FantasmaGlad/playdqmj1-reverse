use std::str::{FromStr, SplitWhitespace};

pub struct Words<'l>(SplitWhitespace<'l>);

impl<'l> Words<'l> {
    pub fn new(text: &'l str) -> Self {
        Self(text.split_whitespace())
    }

    pub fn text(&mut self, name: &str) -> Result<&'l str, String> {
        self.0.next().ok_or_else(|| format!("missing {name}"))
    }

    pub fn number<T: FromStr>(&mut self, name: &str) -> Result<T, String> {
        parse(self.text(name)?, name)
    }

    pub fn numbers<const N: usize, T: FromStr + Copy + Default>(
        &mut self,
        name: &str,
    ) -> Result<[T; N], String> {
        let mut values = [T::default(); N];
        for value in &mut values {
            *value = self.number(name)?;
        }
        Ok(values)
    }

    pub fn rest<T: FromStr>(self, name: &str) -> Result<Vec<T>, String> {
        self.0.map(|word| parse(word, name)).collect()
    }

    pub fn end(mut self) -> Result<(), String> {
        self.0
            .next()
            .map_or(Ok(()), |word| Err(format!("unexpected word {word}")))
    }

    pub fn is_empty(&self) -> bool {
        self.0.clone().next().is_none()
    }
}

fn parse<T: FromStr>(word: &str, name: &str) -> Result<T, String> {
    word.parse().map_err(|_| format!("invalid {name}: {word}"))
}

pub fn list<T: ToString>(values: impl IntoIterator<Item = T>) -> String {
    let words: Vec<String> = values.into_iter().map(|value| value.to_string()).collect();
    words.join(",")
}

pub fn encode_hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    bytes
        .iter()
        .flat_map(|byte| [byte >> 4, byte & 0x0F])
        .map(|half| char::from(DIGITS[usize::from(half)]))
        .collect()
}

pub fn decode_hex(text: &str) -> Result<Vec<u8>, String> {
    let (pairs, odd) = text.as_bytes().as_chunks::<2>();
    if !odd.is_empty() {
        return Err("odd number of hexadecimal digits".to_owned());
    }
    pairs
        .iter()
        .map(|&[high, low]| Ok((digit(high)? << 4) | digit(low)?))
        .collect()
}

fn digit(symbol: u8) -> Result<u8, String> {
    match symbol {
        b'0'..=b'9' => Ok(symbol - b'0'),
        b'a'..=b'f' => Ok(symbol - b'a' + 10),
        _ => Err(format!("invalid hexadecimal digit {symbol:#04x}")),
    }
}
