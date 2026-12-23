use std::collections::BTreeSet;
use std::fmt;

use super::Value;

const MAX_DEPTH: usize = 32;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ParseError {
    line: usize,
    reason: &'static str,
}

impl fmt::Display for ParseError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "line {}: {}", self.line, self.reason)
    }
}

impl std::error::Error for ParseError {}

pub fn parse(text: &str) -> Result<Value, ParseError> {
    let mut parser = Parser { text, offset: 0 };
    let value = parser.value(0)?;
    parser.skip_blanks();
    if parser.offset == text.len() {
        Ok(value)
    } else {
        Err(parser.error("text after the document"))
    }
}

struct Parser<'a> {
    text: &'a str,
    offset: usize,
}

impl Parser<'_> {
    fn error(&self, reason: &'static str) -> ParseError {
        let read = self.text.get(..self.offset).unwrap_or_default();
        let line = 1 + read.matches('\n').count();
        ParseError { line, reason }
    }

    fn peek(&self) -> Option<u8> {
        self.text.as_bytes().get(self.offset).copied()
    }

    fn skip_blanks(&mut self) {
        while matches!(self.peek(), Some(b' ' | b'\n' | b'\r' | b'\t')) {
            self.offset += 1;
        }
    }

    fn accept(&mut self, byte: u8) -> bool {
        self.skip_blanks();
        let found = self.peek() == Some(byte);
        self.offset += usize::from(found);
        found
    }

    fn word(&mut self, word: &str, value: Value) -> Result<Value, ParseError> {
        let rest = self.text.get(self.offset..).unwrap_or_default();
        if !rest.starts_with(word) {
            return Err(self.error("unknown word"));
        }
        self.offset += word.len();
        Ok(value)
    }

    fn value(&mut self, depth: usize) -> Result<Value, ParseError> {
        if depth > MAX_DEPTH {
            return Err(self.error("nested too deeply"));
        }
        self.skip_blanks();
        match self.peek() {
            Some(b'{') => self.object(depth),
            Some(b'[') => self.list(depth),
            Some(b'"') => self.string().map(Value::Text),
            Some(b'0'..=b'9') => self.number(),
            Some(b't') => self.word("true", Value::Bool(true)),
            Some(b'f') => self.word("false", Value::Bool(false)),
            Some(b'n') => self.word("null", Value::Null),
            Some(_) => Err(self.error("a value is neither text, integer, list nor object")),
            None => Err(self.error("the document stops early")),
        }
    }

    fn object(&mut self, depth: usize) -> Result<Value, ParseError> {
        self.offset += 1;
        let mut members: Vec<(String, Value)> = Vec::new();
        let mut names = BTreeSet::new();
        if self.accept(b'}') {
            return Ok(Value::Object(members));
        }
        loop {
            self.skip_blanks();
            if self.peek() != Some(b'"') {
                return Err(self.error("a member has no name"));
            }
            let name = self.string()?;
            if !names.insert(name.clone()) {
                return Err(self.error("a member is given twice"));
            }
            if !self.accept(b':') {
                return Err(self.error("a colon is missing"));
            }
            members.push((name, self.value(depth + 1)?));
            if self.accept(b'}') {
                return Ok(Value::Object(members));
            }
            if !self.accept(b',') {
                return Err(self.error("a comma is missing"));
            }
        }
    }

    fn list(&mut self, depth: usize) -> Result<Value, ParseError> {
        self.offset += 1;
        let mut items = Vec::new();
        if self.accept(b']') {
            return Ok(Value::List(items));
        }
        loop {
            items.push(self.value(depth + 1)?);
            if self.accept(b']') {
                return Ok(Value::List(items));
            }
            if !self.accept(b',') {
                return Err(self.error("a comma is missing"));
            }
        }
    }

    fn number(&mut self) -> Result<Value, ParseError> {
        let start = self.offset;
        while matches!(self.peek(), Some(b'0'..=b'9')) {
            self.offset += 1;
        }
        let digits = self.text.get(start..self.offset).unwrap_or_default();
        if matches!(self.peek(), Some(b'.' | b'e' | b'E')) {
            return Err(self.error("a number is not an integer"));
        }
        if digits.len() > 1 && digits.starts_with('0') {
            return Err(self.error("a number starts with a zero"));
        }
        let number = digits
            .parse()
            .map_err(|_| self.error("a number is too large"))?;
        Ok(Value::Number(number))
    }

    fn string(&mut self) -> Result<String, ParseError> {
        self.offset += 1;
        let mut text = String::new();
        loop {
            let rest = self.text.get(self.offset..).unwrap_or_default();
            let Some(character) = rest.chars().next() else {
                return Err(self.error("a text is not closed"));
            };
            self.offset += character.len_utf8();
            match character {
                '"' => return Ok(text),
                '\\' => text.push(self.escape()?),
                character if character < ' ' => {
                    return Err(self.error("a text holds a control character"));
                }
                character => text.push(character),
            }
        }
    }

    fn escape(&mut self) -> Result<char, ParseError> {
        let escaped = match self.peek() {
            Some(b'"') => '"',
            Some(b'\\') => '\\',
            _ => return Err(self.error("a text holds an unknown escape")),
        };
        self.offset += 1;
        Ok(escaped)
    }
}
