from harness.arm.addresses import Memory

def repeat_while(routine: int, state: int, running: int) -> tuple[int, ...]:
    return (
        0xE92D4010,
        0xE1A04000,
        0xE59FC020,
        0xE12FFF3C,
        0xE59F001C,
        0xE1D000B0,
        0xE3500000 | running,
        0x1A000001,
        0xE2544001,
        0x1AFFFFF7,
        0xE1A00004,
        0xE8BD8010,
        routine,
        state,
    )


def counted_jump(counter: int, target: int) -> tuple[int, ...]:
    return (
        0xE92D0003,
        0xE59F0010,
        0xE5901000,
        0xE2811001,
        0xE5801000,
        0xE8BD0003,
        0xE59FF000,
        counter,
        target,
    )


REPEAT_ADDRESS = Memory.PROGRAMS
JUMPS_ADDRESS = Memory.PROGRAMS + 0x100
COUNTERS_ADDRESS = Memory.PROGRAMS + 0x4000
