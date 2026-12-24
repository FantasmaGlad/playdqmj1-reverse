use super::accesses::{Base, FunctionAccesses, ModuleAccesses, Reach};
use super::form::Word;
use crate::facts::{Place, address, list, read_address, read_list, read_size};
use crate::image::Module;
use crate::json::Value;

const VERSION: u64 = 1;

fn offset(value: i32) -> Value {
    let sign = if value < 0 { "-" } else { "" };
    Value::Text(format!("{sign}{:#x}", value.unsigned_abs()))
}

fn read_offset(value: &Value) -> Option<i32> {
    let text = value.as_text()?;
    let (sign, digits) = match text.strip_prefix('-') {
        Some(digits) => (-1, digits),
        None => (1, text),
    };
    let size = i64::from_str_radix(digits.strip_prefix("0x")?, 16).ok()?;
    i32::try_from(sign * size).ok()
}

impl Base {
    fn to_value(self) -> Value {
        let (kind, place) = match self {
            Self::Argument(word) => {
                return Value::object([
                    ("kind", Value::text("argument")),
                    ("argument", Value::text(word.to_string())),
                ]);
            }
            Self::Fixed(place) => ("fixed", Some(place)),
            Self::Loaded(place) => ("loaded", Some(place)),
            Self::Result(place) => ("result", place),
            Self::Unknown => ("unknown", None),
        };
        let mut members = vec![("kind".to_owned(), Value::text(kind))];
        if let Some(Value::Object(place)) = place.map(Place::to_value) {
            members.extend(place);
        }
        Value::Object(members)
    }

    fn read(value: &Value) -> Option<Self> {
        let place = value.get("address").map(|_| Place::read(value));
        Some(match (value.get("kind")?.as_text()?, place) {
            ("argument", None) => Self::Argument(Word::named(value.get("argument")?.as_text()?)?),
            ("fixed", Some(place)) => Self::Fixed(place?),
            ("loaded", Some(place)) => Self::Loaded(place?),
            ("result", Some(place)) => Self::Result(Some(place?)),
            ("result", None) => Self::Result(None),
            ("unknown", None) => Self::Unknown,
            _ => return None,
        })
    }
}

impl Reach {
    fn to_value(&self) -> Value {
        Value::object([
            ("at", address(self.site)),
            ("base", self.base.to_value()),
            (
                "steps",
                list(&self.steps, |step| Value::Number((*step).into())),
            ),
            ("offset", offset(self.offset)),
            ("width", Value::Number(self.width.into())),
            ("signed", self.signed.map_or(Value::Null, Value::Bool)),
            ("write", Value::Bool(self.writes)),
        ])
    }

    fn read(value: &Value) -> Option<Self> {
        let flag = |name| match value.get(name)? {
            Value::Bool(flag) => Some(Some(*flag)),
            Value::Null => Some(None),
            _ => None,
        };
        Some(Self {
            site: read_address(value.get("at")?)?,
            base: Base::read(value.get("base")?)?,
            steps: read_list(value.get("steps")?, read_size)?,
            offset: read_offset(value.get("offset")?)?,
            width: read_size(value.get("width")?)?,
            signed: flag("signed")?,
            writes: flag("write")??,
        })
    }
}

impl FunctionAccesses {
    fn to_value(&self) -> Value {
        Value::object([
            ("address", address(self.address)),
            ("accesses", list(&self.accesses, Reach::to_value)),
        ])
    }

    fn read(value: &Value) -> Option<Self> {
        Some(Self {
            address: read_address(value.get("address")?)?,
            accesses: read_list(value.get("accesses")?, Reach::read)?,
        })
    }
}

impl ModuleAccesses {
    pub fn to_value(&self) -> Value {
        Value::object([
            ("schema", Value::Number(VERSION)),
            ("module", Value::text(self.module.name())),
            (
                "functions",
                list(&self.functions, FunctionAccesses::to_value),
            ),
        ])
    }

    pub fn read(value: &Value) -> Option<Self> {
        let read = Self {
            module: Module::named(value.get("module")?.as_text()?)?,
            functions: read_list(value.get("functions")?, FunctionAccesses::read)?,
        };
        (read.to_value() == *value).then_some(read)
    }
}
