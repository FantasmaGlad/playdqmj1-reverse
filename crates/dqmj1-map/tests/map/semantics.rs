use dqmj1_map::decode::{
    ALWAYS, Access, Action, Combination, Mode, Operand, Semantics, Shift, Start, Transfer, decode,
    semantics,
};

fn arm(word: u32) -> Semantics {
    let bytes = word.to_le_bytes();
    semantics(Mode::Arm, &bytes, &decode(Mode::Arm, &bytes, 0))
}

fn thumb(half: u16) -> Semantics {
    let bytes = half.to_le_bytes();
    semantics(Mode::Thumb, &bytes, &decode(Mode::Thumb, &bytes, 0))
}

fn moved(semantics: Semantics) -> Option<Transfer> {
    match semantics.action {
        Action::Transfer(transfer) => Some(transfer),
        _ => None,
    }
}

const fn shifted(register: u8, shift: Shift) -> Operand {
    Operand::Register { register, shift }
}

#[test]
fn an_operation_has_its_operands_and_its_shift() {
    let cases = [
        (0xE1A0_0020, Action::Move(shifted(0, Shift::Right(32)))),
        (0xE1A0_0FC1, Action::Move(shifted(1, Shift::Arithmetic(31)))),
        (0xE1A0_0211, Action::Move(shifted(1, Shift::Unknown))),
        (0xE3E0_0000, Action::Invert(Operand::Constant(0))),
        (
            0xE061_0182,
            Action::Combine {
                kind: Combination::Subtract,
                left: shifted(2, Shift::Left(3)),
                right: Operand::plain(1),
            },
        ),
        (
            0xE020_3291,
            Action::Multiply {
                left: 1,
                right: 2,
                plus: Some(3),
                halves: false,
            },
        ),
        (
            0xE160_0281,
            Action::Multiply {
                left: 1,
                right: 2,
                plus: None,
                halves: true,
            },
        ),
        (0xE160_02A1, Action::Unknown),
        (0xE16F_0F11, Action::CountZeros),
    ];
    for (word, action) in cases {
        assert_eq!(arm(word).action, action, "{word:#x}");
    }
}

#[test]
fn flags_change_with_a_comparison_a_mark_or_a_call() {
    for (word, condition, changes) in [
        (0xE350_0000, ALWAYS, true),
        (0x02A0_0001, 0, false),
        (0xE2B0_0001, ALWAYS, true),
        (0xE121_F000, ALWAYS, true),
        (0x1B00_0000, 1, true),
        (0xE12F_FF31, ALWAYS, true),
        (0xEA00_0000, ALWAYS, false),
        (0xE590_0000, ALWAYS, false),
    ] {
        let found = arm(word);
        let found = (found.condition, found.changes_flags);
        assert_eq!(found, (condition, changes), "{word:#x}");
    }
}

#[test]
fn a_transfer_has_its_place_its_registers_and_its_sign() {
    let index = |down| Start::Index {
        register: 2,
        shift: Shift::Left(2),
        down,
    };
    for (word, start, registers, width, signed, writes_back) in [
        (0xE1D1_00D4, Start::Offset(4), 1, 1, true, None),
        (0xE1D1_00F4, Start::Offset(4), 1, 2, true, None),
        (0xE1D1_00B4, Start::Offset(4), 1, 2, false, None),
        (0xE1C1_00D8, Start::Offset(8), 3, 8, false, None),
        (0xE791_0102, index(false), 1, 4, false, None),
        (0xE711_0102, index(true), 1, 4, false, None),
        (
            0xE691_0102,
            Start::Offset(0),
            1,
            4,
            false,
            Some(index(false)),
        ),
        (
            0xE92D_4010,
            Start::Offset(-8),
            0x4010,
            4,
            false,
            Some(Start::Offset(-8)),
        ),
        (0xE101_0092, Start::Offset(0), 1, 4, false, None),
        (0xE141_0092, Start::Offset(0), 1, 1, false, None),
    ] {
        let found = moved(arm(word));
        let found = found.map(|moved| {
            let Transfer {
                start,
                registers,
                width,
                signed,
                writes_back,
                ..
            } = moved;
            (start, registers, width, signed, writes_back)
        });
        let expected = (start, registers, width, signed, writes_back);
        assert_eq!(found, Some(expected), "{word:#x}");
    }
}

#[test]
fn thumb_moves_the_stack_and_extends_the_sign() {
    for (half, amount) in [(0xB082, -8_i32), (0xB002, 8)] {
        let expected = Action::Combine {
            kind: Combination::Add,
            left: Operand::plain(13),
            right: Operand::Constant(amount.cast_unsigned()),
        };
        assert_eq!(thumb(half).action, expected, "{half:#x}");
    }
    for (half, signed) in [
        (0x5640, true),
        (0x5E40, true),
        (0x5C40, false),
        (0x5A40, false),
    ] {
        assert_eq!(
            moved(thumb(half)).map(|moved| moved.signed),
            Some(signed),
            "{half:#x}"
        );
    }
    for (half, access, start) in [
        (0xB510, Access::Store, Start::Offset(-8)),
        (0xBD10, Access::Load, Start::Offset(0)),
    ] {
        let found = moved(thumb(half)).map(|moved| (moved.access, moved.start));
        assert_eq!(found, Some((access, start)), "{half:#x}");
    }
}
