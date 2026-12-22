import unittest

from harness.arm import programs
from harness.arm.addresses import Bits, Memory
from harness.arm.machine import RETURN, RETURN_ONE, ArmFault, Machine, field, turns

CODE = Memory.MAIN + 0x1000
CELL = Memory.MAIN + 0x2000
ADD_ARGUMENTS = (0xE0800001, 0xE0800002, 0xE0800003, 0xE12FFF1E)
LOOP_FOREVER = (0xEAFFFFFE,)
READ_ARGUMENT = (0xE5900000, 0xE12FFF1E)
SKIP_LINK = (0xE3A0F000,)
COUNT_CONTEXT = (0xE5950000, 0xE2800001, 0xE5850000, 0xE1A00000, 0xE1A00000)
COUNT_CELL = (0xE59F100C, 0xE1D100B0, 0xE2800001, 0xE1C100B0, 0xE12FFF1E, CELL)


class MachineTest(unittest.TestCase):
    def setUp(self):
        self.machine = Machine()

    def test_a_call_passes_four_arguments_and_returns(self):
        self.machine.write_words(CODE, ADD_ARGUMENTS)
        self.assertEqual(self.machine.call(CODE, 1, 20, 300, 4_000), 4_321)
        self.assertEqual(self.machine.call(CODE, -1, 1, 0, 0), 0)

    def test_a_call_that_never_returns_is_refused_at_the_limit(self):
        self.machine.write_words(CODE, LOOP_FOREVER)
        with self.assertRaisesRegex(ArmFault, "after 1000 instructions, expected to stop"):
            self.machine.call(CODE, limit=1_000)

    def test_an_access_outside_the_memory_names_its_place_and_address(self):
        self.machine.write_words(CODE, READ_ARGUMENT)
        with self.assertRaisesRegex(ArmFault, "at 0x02001000 for address 0x50000000"):
            self.machine.call(CODE, 0x50000000)

    def test_a_jump_outside_the_memory_is_refused(self):
        self.machine.write_words(CODE, SKIP_LINK)
        with self.assertRaises(ArmFault):
            self.machine.call(CODE)

    def test_a_span_stops_where_an_earlier_span_started(self):
        self.machine.write_words(CODE, COUNT_CONTEXT)
        self.machine.run_span(CODE + 12, CODE + 20, CELL)
        for expected in (1, 2, 3):
            self.machine.run_span(CODE, CODE + 12, CELL)
            self.assertEqual(self.machine.r32(CELL), expected)

    def test_a_call_that_passes_its_stop_leaves_the_next_calls_intact(self):
        self.machine.write_words(CODE, RETURN_ONE)
        with self.assertRaises(ArmFault):
            self.machine.call(CODE, stop=CODE + 0x100)
        self.assertEqual(self.machine.call(CODE), 1)
        self.assertEqual(self.machine.call(CODE, stop=CODE + 4), 1)

    def test_a_run_ends_at_the_first_write_to_an_address(self):
        self.machine.write_words(CODE, (0xE3A00005, 0xE5C50000, 0xE3A00006, 0xE5C50000, *RETURN))
        self.assertEqual(self.machine.run_until_written(CODE, CELL, CELL), 5)
        silent = CODE + 0x100
        self.machine.write_words(silent, RETURN_ONE)
        with self.assertRaisesRegex(ArmFault, "nothing is written at 0x02002000"):
            self.machine.run_until_written(silent, CELL, CELL, limit=2)
        self.assertEqual(self.machine.call(silent), 1)

    def test_a_watched_address_calls_its_action(self):
        self.machine.write_words(CODE, RETURN_ONE)
        seen = []
        self.machine.on_execute(CODE, lambda: seen.append(self.machine.r32(CODE)))
        self.assertEqual(self.machine.call(CODE), 1)
        self.assertEqual(seen, [RETURN_ONE[0]])

    def test_values_are_little_endian_and_wrap(self):
        self.machine.w32(CELL, -2)
        self.machine.w8(CELL, 0x101)
        self.assertEqual(self.machine.r32(CELL), 0xFFFFFF01)
        self.machine.w16(CELL, 0x18000)
        self.assertEqual((self.machine.r16(CELL), self.machine.s16(CELL)), (0x8000, -0x8000))


class ProgramTest(unittest.TestCase):
    def setUp(self):
        self.machine = Machine()
        self.machine.write_words(CODE, COUNT_CELL)

    def _repeat(self, running, steps):
        words = programs.repeat_while(CODE, CELL, running)
        self.machine.write_words(programs.REPEAT_ADDRESS, words)
        return self.machine.call(programs.REPEAT_ADDRESS, steps)

    def test_a_routine_repeats_while_the_state_holds(self):
        self.machine.w16(CELL, 3)
        self.assertEqual(self._repeat(4, 10), 9)
        self.assertEqual(self.machine.r16(CELL), 5)

    def test_a_routine_that_keeps_its_state_exhausts_its_steps(self):
        self.machine.write_words(CODE, RETURN)
        self.machine.w16(CELL, 4)
        self.assertEqual(self._repeat(4, 10), 0)

    def test_a_counted_jump_counts_and_keeps_the_arguments(self):
        self.machine.write_words(CODE, ADD_ARGUMENTS)
        self.machine.write_words(programs.JUMPS_ADDRESS, programs.counted_jump(CELL, CODE))
        self.assertEqual(self.machine.call(programs.JUMPS_ADDRESS, 1, 2, 3, 4), 10)
        self.assertEqual(self.machine.call(programs.JUMPS_ADDRESS, 5, 6, 7, 8), 26)
        self.assertEqual(self.machine.r32(CELL), 2)


class BitsTest(unittest.TestCase):
    def test_a_field_reads_only_its_own_bits(self):
        bits = Bits(1, 4, 2, 2, 1, 3)
        self.assertEqual(field(bytes((0xFF, 0b0010_1111, 0xFF)), bits), 2)
        self.assertEqual(turns(bytes((0xFF, 0xFF, 0b1111_1010)), bits), 5)
