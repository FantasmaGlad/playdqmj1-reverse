use std::collections::BTreeSet;

use super::form::{Form, Root};
use super::value::Value;
use crate::decode::{Access, Transfer};

const WORD: u32 = 4;

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct Touch {
    pub site: u32,
    pub form: Form,
    pub width: u32,
    pub signed: Option<bool>,
    pub writes: bool,
}

pub fn note(site: u32, transfer: &Transfer, places: &Value, touches: &mut BTreeSet<Touch>) {
    let count = if transfer.block {
        transfer.registers.count_ones()
    } else {
        1
    };
    let width = u32::from(transfer.width) * count;
    let stores = transfer.access == Access::Store;
    let kinds: &[bool] = if transfer.swaps {
        &[false, true]
    } else {
        &[stores]
    };
    for form in widest(places) {
        touches.extend(kinds.iter().map(|&writes| Touch {
            site,
            form,
            width,
            signed: (!writes && width < WORD).then_some(transfer.signed),
            writes,
        }));
    }
}

fn widest(places: &Value) -> Vec<Form> {
    let mut found: Vec<Form> = Vec::new();
    for form in places.forms().filter(|form| form.root != Root::Frame) {
        let mut form = form.placed();
        if let Some(known) = found.iter_mut().find(|known| known.spans(&form)) {
            known.offset = known.offset.min(form.offset);
            continue;
        }
        found.retain(|known| {
            let covered = form.spans(known);
            if covered {
                form.offset = form.offset.min(known.offset);
            }
            !covered
        });
        found.push(form);
    }
    found
}
