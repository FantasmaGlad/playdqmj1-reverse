use super::Territory;
use crate::decode::{Flow, Mode};

const MAX_INSTRUCTIONS: usize = 3;

pub fn unreachable_epilogue(territory: &Territory<'_>, start: u32) -> Option<u32> {
    let (&entry, function) = territory.functions.range(..start).next_back()?;
    let body = &function.body;
    let (_, last) = body.steps.last_key_value()?;
    let stops = !last.next && last.instruction.flow != Flow::Return;
    let touches = body.end() == start && body.code_end() == start;
    (stops && touches && is_epilogue(territory, start, body.mode)).then_some(entry)
}

fn is_epilogue(territory: &Territory<'_>, start: u32, mode: Mode) -> bool {
    let mut address = start;
    for _ in 0..MAX_INSTRUCTIONS {
        let instruction = territory.image.instruction(mode, address);
        if instruction.conditional {
            return false;
        }
        match instruction.flow {
            Flow::Return => return true,
            Flow::Next if instruction.unstacks() => address += instruction.size,
            _ => return false,
        }
    }
    false
}
