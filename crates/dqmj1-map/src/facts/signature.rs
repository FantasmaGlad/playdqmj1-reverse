use dqmj1_extract::digest::sha256_hex;

use super::{Atlas, Span};
use crate::decode::{Flow, Mode};
use crate::survey::Function;
use crate::survey::Territory;

pub fn sign(
    atlas: Atlas<'_>,
    territory: &Territory<'_>,
    function: &Function,
    span: Span,
) -> String {
    let image = &territory.image;
    let mut bytes = image.range(span.address, span.end()).to_vec();
    let mut clear = |address: u32, mask: &[u8]| {
        let offset = address.wrapping_sub(span.address) as usize;
        let field = bytes.iter_mut().skip(offset);
        for (byte, mask) in field.zip(mask) {
            *byte &= !mask;
        }
    };
    for (&address, step) in &function.body.steps {
        let outside = match step.instruction.flow {
            Flow::Call { .. } => true,
            Flow::Jump { target } => !(span.address..span.end()).contains(&target),
            _ => false,
        };
        if outside {
            clear(address, relocated(function.body.mode));
        }
    }
    for &address in function.body.literals.keys() {
        let points = image.word(address).is_some_and(|value| {
            let mut over = atlas.over(image.module, value);
            over.next().is_some()
        });
        if points && address.is_multiple_of(4) {
            clear(address, &[0xFF; 4]);
        }
    }
    bytes.extend_from_slice(function.body.mode.name().as_bytes());
    sha256_hex(&bytes)
}

const fn relocated(mode: Mode) -> &'static [u8] {
    match mode {
        Mode::Arm => &[0xFF, 0xFF, 0xFF, 0x00],
        Mode::Thumb => &[0xFF, 0x07, 0xFF, 0x07],
    }
}
