use crate::MapError;
use crate::json::Pattern;

const WORDS: [&str; 26] = [
    "bool",
    "break",
    "byte",
    "case",
    "char",
    "code",
    "default",
    "do",
    "else",
    "false",
    "for",
    "goto",
    "if",
    "int",
    "int3",
    "longlong",
    "return",
    "short",
    "switch",
    "true",
    "uint",
    "ulonglong",
    "undefined",
    "ushort",
    "void",
    "while",
];
const FORMS: [&str; 35] = [
    "^[0-9]{1,10}$",
    "^[0-9]{1,10}U$",
    "^0x[0-9a-f]{1,16}$",
    "^0x[0-9a-f]{1,16}U$",
    "^undefined[12348]$",
    "^[ap]{0,2}[bcilsu]Var[0-9]{1,3}$",
    "^[ap]{0,2}[bcilsu]Stack_[0-9a-f]{1,4}$",
    "^uRam[0-9a-f]{8}$",
    "^param_[0-9]{1,2}$",
    "^local_[0-9a-f]{1,4}$",
    "^_local_[0-9a-f]{1,4}$",
    "^in_r[0-9]{1,2}$",
    "^in_lr$",
    "^in_CY$",
    "^in_ZR$",
    "^in_stack_[0-9a-f]{8}$",
    "^unaff_r[0-9]{1,2}$",
    "^extraout_r[0-9]{1,2}$",
    "^extraout_r[0-9]{1,2}_[0-9]{2}$",
    "^FUN_[0-9a-f]{8}$",
    "^DAT_[0-9a-f]{8}$",
    "^_DAT_[0-9a-f]{8}$",
    "^LAB_[0-9a-f]{8}$",
    "^_LAB_[0-9a-f]{8}$",
    "^s_[0-9a-f]{8}$",
    "^PTR_s_[0-9a-f]{8}$",
    "^PTR_DAT_[0-9a-f]{8}$",
    "^PTR_FUN_[0-9a-f]{8}$",
    "^func_0x[0-9a-f]{8}$",
    "^code_r0x[0-9a-f]{8}$",
    "^switchD_[0-9a-f]{8}_default$",
    "^SBORROW[1248]$",
    "^CARRY[1248]$",
    "^SUB[1-8]{2}$",
    "^CONCAT[1-8]{2}$",
];
const JUMP: &str = "UNRECOVERED_JUMPTABLE";
const PIECE: &str = "^_[0-7]_[1-8]_$";
const SYMBOLS: &str = " \n!%&()*+,-./:;<=>[]^{|}~";

#[derive(Debug)]
pub struct Vocabulary {
    forms: Vec<Pattern>,
    piece: Pattern,
}

impl Vocabulary {
    pub fn new() -> Result<Self, MapError> {
        let read = |form: &str| {
            let unread = || MapError::Refused(vec![format!("the form {form} is not read")]);
            Pattern::parse(form).ok_or_else(unread)
        };
        Ok(Self {
            forms: FORMS.into_iter().map(read).collect::<Result<_, _>>()?,
            piece: read(PIECE)?,
        })
    }

    pub fn unknown<'t>(&self, text: &'t str) -> Option<&'t str> {
        let mut rest = text;
        let mut before = None;
        while let Some(first) = rest.chars().next() {
            let end = rest.find(|letter| !is_word(letter)).unwrap_or(rest.len());
            let (token, after) = rest.split_at(end.max(first.len_utf8()));
            let known = if end == 0 {
                SYMBOLS.contains(first)
            } else {
                self.knows(token) || (before == Some('.') && self.piece.accepts(token))
            };
            if !known {
                return Some(token);
            }
            before = Some(first);
            rest = after;
        }
        None
    }

    fn knows(&self, word: &str) -> bool {
        WORDS.contains(&word) || word == JUMP || self.forms.iter().any(|form| form.accepts(word))
    }
}

const fn is_word(letter: char) -> bool {
    letter.is_ascii_alphanumeric() || letter == '_'
}
