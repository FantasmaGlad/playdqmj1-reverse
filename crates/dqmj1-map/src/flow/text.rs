use super::build::{Answer, FunctionFlow, ModuleFlow};
use super::form::Word;
use super::kind::Kind;
use super::solve::Left;
use super::tables::Table;
use super::unreached::{Island, Nature};
use crate::facts::{address, list, read_address, read_list, read_size};
use crate::image::Module;
use crate::json::Value;

const VERSION: u64 = 1;

impl Left {
    fn to_value(&self) -> Value {
        let kinds = self.kinds.iter().map(|kind| Value::text(kind.name()));
        let words = self.words.iter().map(|word| Value::text(word.to_string()));
        Value::List(kinds.chain(words).collect())
    }

    fn read(value: &Value) -> Option<Self> {
        let mut left = Self::default();
        for name in value.as_list()? {
            let name = name.as_text()?;
            match Kind::named(name) {
                Some(kind) => drop(left.kinds.insert(kind)),
                None => drop(left.words.insert(Word::named(name)?)),
            }
        }
        (left.to_value() == *value).then_some(left)
    }
}

impl Table {
    fn to_value(&self) -> Value {
        Value::object([
            ("address", address(self.address)),
            ("cases", Value::Number(self.cases.into())),
            ("first", address(self.first)),
            ("lowest", Value::Number(self.lowest.into())),
        ])
    }

    fn read(value: &Value) -> Option<Self> {
        Some(Self {
            address: read_address(value.get("address")?)?,
            cases: read_size(value.get("cases")?)?,
            first: read_address(value.get("first")?)?,
            lowest: read_size(value.get("lowest")?)?,
        })
    }
}

impl Island {
    fn to_value(&self) -> Value {
        Value::object([
            ("address", address(self.address)),
            ("size", Value::Number(self.size.into())),
            ("name", Value::text(self.nature.name())),
        ])
    }

    fn read(value: &Value) -> Option<Self> {
        Some(Self {
            address: read_address(value.get("address")?)?,
            size: read_size(value.get("size")?)?,
            nature: Nature::named(value.get("name")?.as_text()?)?,
        })
    }
}

fn name(word: Word) -> Value {
    Value::text(word.to_string())
}

fn uncertain(item: &(Word, String)) -> Value {
    Value::object([
        ("argument", Value::text(item.0.to_string())),
        ("reason", Value::text(&item.1)),
    ])
}

fn read_uncertain(value: &Value) -> Option<(Word, String)> {
    let word = Word::named(value.get("argument")?.as_text()?)?;
    Some((word, value.get("reason")?.as_text()?.to_owned()))
}

impl FunctionFlow {
    fn to_value(&self) -> Value {
        let words = self.arguments.iter();
        let registers = words.clone().filter_map(|word| match word {
            Word::Register(_) => Some(name(*word)),
            Word::Stack(_) => None,
        });
        let stacked = words.filter_map(|word| match word {
            Word::Stack(index) => Some(Value::Number((*index).into())),
            Word::Register(_) => None,
        });
        Value::object([
            ("address", address(self.address)),
            ("arguments", Value::List(registers.collect())),
            ("stack_arguments", Value::List(stacked.collect())),
            ("uncertain_arguments", list(&self.uncertain, uncertain)),
            (
                "unusual_registers",
                Value::List(self.unusual.iter().copied().map(name).collect()),
            ),
            ("result", self.result.to_value()),
            ("result_read", Value::text(self.result_read.name())),
            ("result_high", self.result_high.to_value()),
            (
                "result_high_read",
                Value::text(self.result_high_read.name()),
            ),
            ("jumps", list(&self.jumps, Table::to_value)),
            ("unreached", list(&self.unreached, Island::to_value)),
        ])
    }

    fn read(value: &Value) -> Option<Self> {
        let register = |name: &Value| {
            Word::named(name.as_text()?).filter(|word| matches!(word, Word::Register(_)))
        };
        let registers = read_list(value.get("arguments")?, register);
        let unusual = read_list(value.get("unusual_registers")?, register)?;
        let stacked = read_list(value.get("stack_arguments")?, read_size)?;
        let stacked = stacked.into_iter().map(Word::Stack);
        let answer = |name| Answer::named(value.get(name)?.as_text()?);
        Some(Self {
            address: read_address(value.get("address")?)?,
            arguments: registers?.into_iter().chain(stacked).collect(),
            uncertain: read_list(value.get("uncertain_arguments")?, read_uncertain)?,
            unusual: unusual.into_iter().collect(),
            result: Left::read(value.get("result")?)?,
            result_read: answer("result_read")?,
            result_high: Left::read(value.get("result_high")?)?,
            result_high_read: answer("result_high_read")?,
            jumps: read_list(value.get("jumps")?, Table::read)?,
            unreached: read_list(value.get("unreached")?, Island::read)?,
        })
    }
}

impl ModuleFlow {
    pub fn to_value(&self) -> Value {
        Value::object([
            ("schema", Value::Number(VERSION)),
            ("module", Value::text(self.module.name())),
            ("functions", list(&self.functions, FunctionFlow::to_value)),
        ])
    }

    pub fn read(value: &Value) -> Option<Self> {
        let read = Self {
            module: Module::named(value.get("module")?.as_text()?)?,
            functions: read_list(value.get("functions")?, FunctionFlow::read)?,
        };
        (read.to_value() == *value).then_some(read)
    }
}
