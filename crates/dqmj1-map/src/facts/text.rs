use std::collections::BTreeMap;

use super::{Counterpart, Facts, FunctionFacts, Place, Span, VERSION};
use crate::decode::Mode;
use crate::image::Module;
use crate::json::Value;

const REGION: &str = "eur";

pub(crate) fn address(value: u32) -> Value {
    Value::Text(format!("{value:#010x}"))
}

pub(crate) fn read_digits(text: &str) -> Option<u32> {
    let digits = text.strip_prefix("0x").filter(|digits| {
        let mut bytes = digits.bytes();
        digits.len() == 8 && bytes.all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'))
    })?;
    u32::from_str_radix(digits, 16).ok()
}

pub(crate) fn read_address(value: &Value) -> Option<u32> {
    let digits = value.as_text()?.strip_prefix("0x")?;
    u32::from_str_radix(digits, 16).ok()
}

pub(crate) fn read_size(value: &Value) -> Option<u32> {
    u32::try_from(value.as_number()?).ok()
}

pub(crate) fn list<T>(items: &[T], write: impl Fn(&T) -> Value) -> Value {
    Value::List(items.iter().map(write).collect())
}

pub(crate) fn read_list<T>(value: &Value, read: impl Fn(&Value) -> Option<T>) -> Option<Vec<T>> {
    value.as_list()?.iter().map(read).collect()
}

impl Place {
    pub(crate) fn to_value(self) -> Value {
        let module = self.module.map(|module| Value::text(module.name()));
        Value::object([
            ("module", module.unwrap_or(Value::Null)),
            ("address", address(self.address)),
        ])
    }

    pub(crate) fn read(value: &Value) -> Option<Self> {
        let module = match value.get("module")? {
            Value::Null => None,
            name => Some(Module::named(name.as_text()?)?),
        };
        Some(Self {
            module,
            address: read_address(value.get("address")?)?,
        })
    }
}

impl Span {
    fn to_value(self) -> Value {
        Value::object([
            ("address", address(self.address)),
            ("size", Value::Number(self.size.into())),
        ])
    }

    fn read(value: &Value) -> Option<Self> {
        Some(Self {
            address: read_address(value.get("address")?)?,
            size: read_size(value.get("size")?)?,
        })
    }
}

impl Counterpart {
    fn to_value(&self) -> Value {
        Value::object([
            ("address", address(self.address)),
            ("size", Value::Number(self.size.into())),
            ("signature", Value::text(&self.signature)),
        ])
    }

    fn read(value: &Value) -> Option<Self> {
        Some(Self {
            address: read_address(value.get("address")?)?,
            size: read_size(value.get("size")?)?,
            signature: value.get("signature")?.as_text()?.to_owned(),
        })
    }
}

impl FunctionFacts {
    fn to_value(&self) -> Value {
        let regions = self.regions.iter();
        let regions = regions.map(|(region, found)| (region.clone(), found.to_value()));
        Value::object([
            ("address", address(self.span.address)),
            ("size", Value::Number(self.span.size.into())),
            ("mode", Value::text(self.mode.name())),
            ("signature", Value::text(&self.signature)),
            ("calls", list(&self.calls, |place| place.to_value())),
            (
                "indirect_calls",
                list(&self.indirect_calls, |site| address(*site)),
            ),
            ("reads", list(&self.reads, |place| place.to_value())),
            ("writes", list(&self.writes, |place| place.to_value())),
            ("regions", Value::Object(regions.collect())),
        ])
    }

    fn read(value: &Value) -> Option<Self> {
        let mode = match value.get("mode")?.as_text()? {
            "arm" => Mode::Arm,
            "thumb" => Mode::Thumb,
            _ => return None,
        };
        let regions = value.get("regions")?.as_object()?.iter();
        let regions =
            regions.map(|(region, found)| Some((region.clone(), Counterpart::read(found)?)));
        Some(Self {
            span: Span::read(value)?,
            mode,
            signature: value.get("signature")?.as_text()?.to_owned(),
            calls: read_list(value.get("calls")?, Place::read)?,
            indirect_calls: read_list(value.get("indirect_calls")?, read_address)?,
            reads: read_list(value.get("reads")?, Place::read)?,
            writes: read_list(value.get("writes")?, Place::read)?,
            regions: regions.collect::<Option<BTreeMap<_, _>>>()?,
        })
    }
}

impl Facts {
    pub fn to_value(&self) -> Value {
        let image = Value::object([
            ("region", Value::text(REGION)),
            ("sha256", Value::text(&self.sha256)),
            ("address", address(self.image.address)),
            ("size", Value::Number(self.image.size.into())),
            ("zeroed", Value::Number(self.zeroed.into())),
        ]);
        Value::object([
            ("schema", Value::Number(VERSION)),
            ("module", Value::text(self.module.name())),
            ("image", image),
            ("functions", list(&self.functions, FunctionFacts::to_value)),
            ("data", list(&self.data, |span| span.to_value())),
            (
                "unattributed",
                list(&self.unattributed, |span| span.to_value()),
            ),
        ])
    }

    pub fn read(value: &Value) -> Option<Self> {
        let image = value.get("image")?;
        Some(Self {
            module: Module::named(value.get("module")?.as_text()?)?,
            sha256: image.get("sha256")?.as_text()?.to_owned(),
            image: Span::read(image)?,
            zeroed: read_size(image.get("zeroed")?)?,
            functions: read_list(value.get("functions")?, FunctionFacts::read)?,
            data: read_list(value.get("data")?, Span::read)?,
            unattributed: read_list(value.get("unattributed")?, Span::read)?,
        })
    }
}
