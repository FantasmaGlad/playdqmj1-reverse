use dqmj1_map::decode::{Access, Effect, Flow, Instruction, Mode, Writeback, decode};

const HERE: u32 = 0x0200_1000;

fn arm(word: u32) -> Instruction {
    decode(Mode::Arm, &word.to_le_bytes(), HERE)
}

fn thumb(first: u16, second: u16) -> Instruction {
    let [a, b] = first.to_le_bytes();
    let [c, d] = second.to_le_bytes();
    decode(Mode::Thumb, &[a, b, c, d], HERE)
}

#[test]
fn arm_transfers_of_control() {
    let call = |target, mode| Flow::Call { target, mode };
    let cases = [
        (0xEAFF_FFFE, Flow::Jump { target: HERE }),
        (0xEB00_0001, call(HERE + 12, Mode::Arm)),
        (0xFB00_0001, call(HERE + 14, Mode::Thumb)),
        (0xFAFF_FFFE, call(HERE, Mode::Thumb)),
        (0xE12F_FF1E, Flow::Return),
        (0xE12F_FF1C, Flow::JumpRegister { register: 12 }),
        (0xE12F_FF33, Flow::CallRegister { register: 3 }),
        (0xE1A0_F00E, Flow::Return),
        (0xE1A0_F003, Flow::JumpRegister { register: 3 }),
        (0xE25E_F004, Flow::Return),
        (0xE8BD_8010, Flow::Return),
        (0xE49D_F004, Flow::Return),
        (0xE59F_F000, Flow::JumpLoaded),
        (0x908F_F102, Flow::Table { index: 2 }),
        (0xEF00_0003, Flow::Next),
        (0xE1A0_0000, Flow::Next),
    ];
    for (word, flow) in cases {
        assert_eq!(arm(word).flow, flow, "{word:#010x}");
    }
}

#[test]
fn a_condition_keeps_the_next_instruction_reachable() {
    for (word, continues) in [
        (0x012F_FF1E, true),
        (0xE12F_FF1E, false),
        (0x0A00_0001, true),
        (0xEA00_0001, false),
        (0xEB00_0001, true),
        (0x08BD_8010, true),
    ] {
        assert_eq!(arm(word).continues(), continues, "{word:#010x}");
    }
}

#[test]
fn arm_effects_on_addresses() {
    let load = |base, offset, width, writeback| Effect::Memory {
        access: Access::Load,
        base,
        offset,
        index: None,
        stored: 0,
        width,
        writeback,
    };
    let cases = [
        (
            0xE59F_1010,
            Effect::Literal {
                register: 1,
                address: HERE + 24,
                width: 4,
            },
        ),
        (
            0xE51F_1010,
            Effect::Literal {
                register: 1,
                address: HERE - 8,
                width: 4,
            },
        ),
        (
            0xE1DF_10B4,
            Effect::Literal {
                register: 1,
                address: HERE + 12,
                width: 2,
            },
        ),
        (0xE590_1004, load(0, Some(4), 4, Writeback::None)),
        (0xE490_1004, load(0, Some(0), 4, Writeback::By(4))),
        (
            0xE790_1002,
            Effect::Memory {
                access: Access::Load,
                base: 0,
                offset: None,
                index: Some(2),
                stored: 0,
                width: 4,
                writeback: Writeback::None,
            },
        ),
        (0xE5D0_1004, load(0, Some(4), 1, Writeback::None)),
        (0xE1C0_20D8, load(0, Some(8), 8, Writeback::None)),
        (0xE890_0006, load(0, Some(0), 4, Writeback::None)),
        (0xE8B0_0006, load(0, Some(0), 4, Writeback::By(8))),
        (0xE8B0_0003, load(0, Some(0), 4, Writeback::None)),
        (0xE930_0006, load(0, Some(-8), 4, Writeback::By(-8))),
        (0xE910_0006, load(0, Some(-8), 4, Writeback::None)),
        (0xE990_0006, load(0, Some(4), 4, Writeback::None)),
        (0xE810_0006, load(0, Some(-4), 4, Writeback::None)),
        (
            0xE28F_1010,
            Effect::Constant {
                register: 1,
                value: HERE + 24,
            },
        ),
        (
            0xE3E0_1000,
            Effect::Constant {
                register: 1,
                value: u32::MAX,
            },
        ),
        (
            0xE1A0_1002,
            Effect::Copy {
                register: 1,
                source: 2,
            },
        ),
        (
            0xE242_1010,
            Effect::Offset {
                register: 1,
                base: 2,
                amount: -16,
            },
        ),
        (
            0xE352_0010,
            Effect::Compare {
                register: 2,
                value: 16,
            },
        ),
        (0xEE06_0F10, Effect::Coprocessor),
        (0xE1A0_1102, Effect::None),
    ];
    for (word, effect) in cases {
        assert_eq!(arm(word).effect, effect, "{word:#010x}");
    }
}

#[test]
fn words_that_are_no_instruction_of_this_processor() {
    let refused = [
        0xF000_0000,
        0xE700_0010,
        0xE300_1000,
        0xE060_0090,
        0xE111_1111,
        0xE1B1_1002,
        0xE8BD_0000,
        0xE8BF_0001,
        0xE1C0_10D0,
        0xE1C0_E0D0,
        0xE5DF_F000,
        0xE1D0_F0B0,
        0xEE00_0100,
        0xEDDF_0A00,
        0xE12F_FF2E,
        0xE12F_0F1E,
        0xFC40_0F00,
    ];
    for word in refused {
        assert!(!arm(word).is_valid(), "{word:#010x}");
    }
}

#[test]
fn registers_read_and_written() {
    let cases = [
        (0xE92D_4010, 0b0110_0000_0001_0000, 0b0010_0000_0000_0000),
        (0xE8BD_8010, 0b0010_0000_0000_0000, 0b1010_0000_0001_0000),
        (0xE082_1003, 0b1100, 0b0010),
        (0xE082_1513, 0b10_1100, 0b0010),
        (0xE0E5_4392, 0b0011_1100, 0b0011_0000),
        (0xE5A0_1004, 0b0011, 0b0001),
        (0xE1C0_20D8, 0b0001, 0b1100),
        (0xE1C0_20F8, 0b1101, 0),
        (0xE12F_FF33, 0b1000, 0b0100_0000_0000_0000),
        (0xEF00_0003, 0b1111, 0b1011),
    ];
    for (word, reads, writes) in cases {
        let found = arm(word);
        assert_eq!((found.reads, found.writes), (reads, writes), "{word:#010x}");
    }
}

#[test]
fn thumb_transfers_of_control() {
    let call = |target, mode| Flow::Call { target, mode };
    let cases = [
        ((0xE7FE, 0), 2, Flow::Jump { target: HERE }),
        ((0xD0FE, 0), 2, Flow::Jump { target: HERE }),
        ((0xF000, 0xF802), 4, call(HERE + 8, Mode::Thumb)),
        ((0xF7FF, 0xFFFE), 4, call(HERE, Mode::Thumb)),
        ((0xF000, 0xE802), 4, call(HERE + 8, Mode::Arm)),
        ((0x4770, 0), 2, Flow::Return),
        ((0x4718, 0), 2, Flow::JumpRegister { register: 3 }),
        ((0x4798, 0), 2, Flow::CallRegister { register: 3 }),
        ((0x4778, 0), 2, Flow::JumpRegister { register: 15 }),
        ((0x4487, 0), 2, Flow::Table { index: 0 }),
        ((0xBD10, 0), 2, Flow::Return),
        ((0xBC10, 0), 2, Flow::Next),
        ((0xDF03, 0), 2, Flow::Next),
    ];
    for ((first, second), size, flow) in cases {
        let found = thumb(first, second);
        assert_eq!((found.size, found.flow), (size, flow), "{first:#06x}");
    }
    for (first, second) in [
        (0xF000, 0),
        (0xF800, 0),
        (0xDE00, 0),
        (0xF000, 0xE803),
        (0xB100, 0),
    ] {
        assert!(
            !thumb(first, second).is_valid(),
            "{first:#06x} {second:#06x}"
        );
    }
}

#[test]
fn a_thumb_call_of_arm_code_aims_at_a_word() {
    let bytes = [0x00, 0xF0, 0x02, 0xE8];
    let found = decode(Mode::Thumb, &bytes, HERE + 2);
    let target = HERE + 8;
    let mode = Mode::Arm;
    assert_eq!(found.flow, Flow::Call { target, mode });
}

#[test]
fn thumb_effects_on_addresses() {
    let unaligned = decode(Mode::Thumb, &0x4901_u16.to_le_bytes(), HERE + 2);
    let address = HERE + 8;
    let expected = Effect::Literal {
        register: 1,
        address,
        width: 4,
    };
    assert_eq!(unaligned.effect, expected);
    assert_eq!(thumb(0x4901, 0).effect, expected);
    let store = Effect::Memory {
        access: Access::Store,
        base: 1,
        offset: Some(4),
        index: None,
        stored: 0b0001,
        width: 2,
        writeback: Writeback::None,
    };
    assert_eq!(thumb(0x8088, 0).effect, store);
}

#[test]
fn a_short_slice_is_invalid() {
    for length in 0..4 {
        assert!(!decode(Mode::Arm, &[0; 4][..length], HERE).is_valid());
    }
    assert!(!decode(Mode::Thumb, &[0], HERE).is_valid());
    assert!(!decode(Mode::Thumb, &0xF000_u16.to_le_bytes(), HERE).is_valid());
}
