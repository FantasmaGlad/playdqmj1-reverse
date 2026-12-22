use super::{Territory, body_ends_within};
use crate::decode::{Flow, LINK, Mode, STACK, bit};
use crate::trace::{Body, Defect, trace};

const KEPT_BY_CALLS: u16 = 0b0000_1111_1111_0000;

#[derive(Debug, Clone, Copy)]
pub struct Judge<'a> {
    pub territories: &'a [Territory<'a>],
}

impl Judge<'_> {
    pub fn accepts(&self, territory: &Territory<'_>, body: &Body, end: u32) -> bool {
        body_ends_within(body, end)
            && is_placed(territory, body)
            && (looks_compiled(territory, body) || leads_into_next(territory, body, end))
            && self.targets(territory, body)
    }

    fn targets(&self, territory: &Territory<'_>, body: &Body) -> bool {
        let mut calls = body
            .steps
            .values()
            .filter_map(|step| match step.instruction.flow {
                Flow::Call { target, mode } => Some((target, mode)),
                _ => None,
            });
        let saves = body.saves_link();
        let joins = |target: u32| {
            let other = territory.function_over(target);
            saves && other.is_some_and(|function| function.body.runs(target))
        };
        calls.all(|(target, mode)| self.can_start(territory, target, mode))
            && body
                .leaves
                .iter()
                .all(|&(_, target)| self.can_start(territory, target, body.mode) || joins(target))
    }

    fn can_start(&self, from: &Territory<'_>, target: u32, mode: Mode) -> bool {
        self.territories
            .iter()
            .filter(|other| from.image.module.sees(other.image.module) && other.image.holds(target))
            .any(|other| match other.function_over(target) {
                Some(function) if function.body.entry == target => function.body.mode == mode,
                Some(function) => function.body.is_hole(target),
                None => {
                    let body = trace(&other.image, target, mode, other.next_start(target));
                    looks_compiled(other, &body)
                }
            })
    }
}

fn is_placed(territory: &Territory<'_>, body: &Body) -> bool {
    let first = body.steps.values().next();
    if first.is_none_or(|step| matches!(step.instruction.flow, Flow::Jump { .. })) {
        return false;
    }
    let before = territory.functions.range(..body.entry).next_back();
    let follows = before.is_none_or(|(_, function)| {
        let end = function.body.end();
        body.entry == end || (end % 4 == 2 && body.entry == end + 2)
    });
    body.mode == Mode::Arm || follows
}

fn looks_compiled(territory: &Territory<'_>, body: &Body) -> bool {
    let is_shared = |address: u32| {
        let owner = territory.function_over(address);
        owner.is_none_or(|function| !function.body.runs(address))
    };
    let sound = body.defects.iter().all(|defect| match *defect {
        Defect::LiteralOutside(address) => is_shared(address),
        _ => false,
    });
    sound && is_filled(territory, body) && keeps_registers(body)
}

fn leads_into_next(territory: &Territory<'_>, body: &Body, end: u32) -> bool {
    let next = territory.functions.get(&end);
    let firm =
        next.is_some_and(|function| function.evidence.is_firm() && function.body.mode == body.mode);
    let straight = body
        .steps
        .values()
        .all(|step| !step.instruction.conditional && step.instruction.flow == Flow::Next);
    let only = body.defects.len() == 1 && body.falls_into(end);
    let shape = firm && straight && only && body.mode == Mode::Arm;
    shape && is_filled(territory, body) && keeps_registers(body)
}

fn is_filled(territory: &Territory<'_>, body: &Body) -> bool {
    body.steps
        .keys()
        .all(|address| territory.image.word(address & !3) != Some(0))
}

fn keeps_registers(body: &Body) -> bool {
    let mut written = 0_u16;
    let mut stacked = false;
    let mut expected = body.entry;
    for (&address, step) in &body.steps {
        if address != expected {
            return true;
        }
        let instruction = &step.instruction;
        let saves = instruction.stores_on_stack();
        let read = instruction.reads & KEPT_BY_CALLS & !written;
        let unbalanced = instruction.unstacks() && !stacked;
        stacked |= saves || instruction.lowers_stack();
        if (read != 0 && !saves) || unbalanced {
            return false;
        }
        if instruction.conditional && address == body.entry {
            return false;
        }
        written |= instruction.writes;
        if saves {
            written |= instruction.reads & !bit(STACK) & !bit(LINK);
        }
        if instruction.flow != Flow::Next {
            return true;
        }
        expected = address + instruction.size;
    }
    !body.steps.is_empty()
}
