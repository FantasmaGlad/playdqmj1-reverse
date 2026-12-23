use super::body::Body;
use crate::decode::{Effect, Flow, Instruction, Mode};
use crate::image::Image;

const LOOK_BACK: usize = 16;
const MAX_ENTRIES: u32 = 1_024;
const ARM_ENTRY: u32 = 4;
const THUMB_ENTRY: u32 = 2;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Table {
    pub targets: Vec<u32>,
    pub offsets: Option<(u32, u32)>,
}

pub fn read(
    image: &Image<'_>,
    body: &Body,
    address: u32,
    instruction: &Instruction,
) -> Option<Table> {
    let Flow::Table { index } = instruction.flow else {
        return None;
    };
    match body.mode {
        Mode::Arm => {
            let table = u64::from(address + 2 * ARM_ENTRY);
            let bounded = bound(body, address, index);
            let count = bounded.unwrap_or_else(|| branches(image, address));
            let entries = if count == 0 { 0..1 } else { 1..count + 1 };
            let targets = entries.map(|entry| address + (entry + 1) * ARM_ENTRY);
            (table + u64::from(count) * 4 <= u64::from(body.limit)).then(|| Table {
                targets: targets.collect(),
                offsets: None,
            })
        }
        Mode::Thumb => {
            let count = bound(body, address, index)?;
            let first = address + THUMB_ENTRY;
            let targets = (0..count).map(|entry| {
                let bytes = image.from(first + entry * THUMB_ENTRY).first_chunk()?;
                let distance = i32::from(i16::from_le_bytes(*bytes));
                Some(address.wrapping_add(4).wrapping_add_signed(distance))
            });
            Some(Table {
                targets: targets.collect::<Option<_>>()?,
                offsets: Some((first, first + count * THUMB_ENTRY)),
            })
        }
    }
}

fn bound(body: &Body, address: u32, index: u8) -> Option<u32> {
    let mut register = index;
    let mut first = 0;
    for (_, step) in body.steps.range(..address).rev().take(LOOK_BACK) {
        match step.instruction.effect {
            Effect::Offset {
                register: result,
                base,
                amount,
            } if result == register && amount <= 0 => {
                first += amount.unsigned_abs();
                register = base;
            }
            Effect::Copy {
                register: result,
                source,
            } if result == register => register = source,
            Effect::Compare {
                register: compared,
                value,
            } if compared == register && value > first => {
                let count = value - first + 1;
                return (count <= MAX_ENTRIES).then_some(count);
            }
            _ => {}
        }
    }
    None
}

fn branches(image: &Image<'_>, address: u32) -> u32 {
    let first = address + 2 * ARM_ENTRY;
    let entries = (0..MAX_ENTRIES).take_while(|entry| {
        let instruction = image.instruction(Mode::Arm, first + entry * ARM_ENTRY);
        !instruction.conditional && matches!(instruction.flow, Flow::Jump { .. })
    });
    u32::try_from(entries.count()).unwrap_or(MAX_ENTRIES)
}
