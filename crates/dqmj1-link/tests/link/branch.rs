use dqmj1_link::branch::{hook, retarget};
use dqmj1_map::decode::{Flow, Mode, decode};

use crate::rom::{call, jump, jump_if_equal};
use crate::support::{TestResult, bytes};

const FROM: u32 = 0x0200_1000;

#[test]
fn a_branch_keeps_its_condition_and_its_link() {
    for word in [
        call(FROM, FROM),
        jump(FROM, FROM),
        jump_if_equal(FROM, FROM),
    ] {
        for to in [FROM + 4, FROM - 0x1000, 0x01FF_8580, FROM + 0x01FF_FFFC] {
            let moved = retarget(word, FROM, to);
            assert_eq!(moved.map(|moved| moved >> 24), Some(word >> 24));
            let decoded = decode(Mode::Arm, &moved.unwrap_or(0).to_le_bytes(), FROM);
            let aimed = match decoded.flow {
                Flow::Call { target, .. } | Flow::Jump { target } => target,
                _ => 0,
            };
            assert_eq!(aimed, to);
        }
    }
}

#[test]
fn a_call_reaches_thumb_and_a_jump_does_not() {
    for to in [FROM + 0x100, FROM + 0x102] {
        let moved = retarget(call(FROM, FROM), FROM, to | 1).unwrap_or(0);
        let flow = decode(Mode::Arm, &moved.to_le_bytes(), FROM).flow;
        assert_eq!(
            flow,
            Flow::Call {
                target: to,
                mode: Mode::Thumb
            }
        );
        let back = retarget(moved, FROM, FROM + 8).unwrap_or(0);
        let flow = decode(Mode::Arm, &back.to_le_bytes(), FROM).flow;
        assert_eq!(
            flow,
            Flow::Call {
                target: FROM + 8,
                mode: Mode::Arm
            }
        );
    }
    assert_eq!(retarget(jump(FROM, FROM), FROM, FROM | 1), None);
    assert_eq!(retarget(0x1B00_0000, FROM, FROM | 1), None);
}

#[test]
fn a_place_out_of_reach_or_misaligned_is_refused() {
    let word = call(FROM, FROM);
    assert_eq!(retarget(word, FROM, FROM + 0x0200_0008), None);
    assert_eq!(retarget(word, FROM, FROM + 2), None);
}

#[test]
fn a_hook_jumps_from_each_state() -> TestResult {
    let to = FROM + 0x40;
    assert_eq!(hook(Mode::Arm, FROM, to), Some(bytes(&[jump(FROM, to)])));
    let loads = bytes(&[0xE51F_F004, to | 1]);
    assert_eq!(hook(Mode::Arm, FROM, to | 1), Some(loads.clone()));
    let even = hook(Mode::Thumb, FROM, to | 1).ok_or("no hook")?;
    assert_eq!(even, [&[0x78, 0x47, 0xC0, 0x46][..], &loads].concat());
    let odd = hook(Mode::Thumb, FROM + 2, to).ok_or("no hook")?;
    let last = bytes(&[jump(FROM + 8, to)]);
    assert_eq!(
        odd,
        [&[0xC0, 0x46, 0x78, 0x47, 0xC0, 0x46][..], &last].concat()
    );
    Ok(())
}
