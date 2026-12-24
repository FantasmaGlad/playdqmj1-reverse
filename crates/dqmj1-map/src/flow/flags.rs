use crate::decode::ALWAYS;

pub const EVERY: u16 = u16::MAX;
const STATES: u16 = 16;

const NEGATIVE: u16 = 8;
const ZERO: u16 = 4;
const CARRY: u16 = 2;
const OVERFLOW: u16 = 1;

const fn passes(state: u16, condition: u8) -> bool {
    let (zero, carry) = (state & ZERO != 0, state & CARRY != 0);
    let same = (state & NEGATIVE != 0) == (state & OVERFLOW != 0);
    let holds = match condition >> 1 {
        0 => zero,
        1 => carry,
        2 => state & NEGATIVE != 0,
        3 => state & OVERFLOW != 0,
        4 => carry && !zero,
        5 => same,
        6 => same && !zero,
        _ => return true,
    };
    holds == (condition & 1 == 0)
}

pub fn passing(condition: u8) -> u16 {
    if condition >= ALWAYS {
        return EVERY;
    }
    let states = (0..STATES).filter(|state| passes(*state, condition));
    states.fold(0, |found, state| found | 1 << state)
}
