import struct
import unittest
from dataclasses import replace

from player.cartridge import identify
from player.errors import Refused
from player.flow import course
from player.function import Function
from player.moved import Moves
from tests import fabric
from tests.test_documents import Bench
from tests.test_moved import call

START = 0x02000200
ONE, TWO, FREE = START, START + 8, START + 0x100
MOVE, RETURN, RETURN_IF_EQUAL = 0xE1A00001, 0xE12FFF1E, 0x012FFF1E
THUMB_RETURN = 0x4770


def jump(at, target, condition=14):
    return call(at, target) & 0xFFFFFF | 0x0A000000 | condition << 28


class CourseTest(unittest.TestCase):
    def arm(self, *words):
        return course("arm", START, struct.pack(f"<{len(words)}I", *words))

    def thumb(self, *halves):
        return course("thumb", START, struct.pack(f"<{len(halves)}H", *halves))

    def test_arm_code_that_leaves_does_not_run_on(self):
        for words in (
            (RETURN,), (0xE8BD8010,), (0xE1A0F00E,), (0xE49DF004,), (0xE51FF004, 0x02000000),
            (jump(START, START),), (jump(START, START + 0x800),), (0xE12FFF33, RETURN),
            (0xE3500001, 0x908FF100, jump(START + 8, START + 20), jump(START + 12, START + 20),
             jump(START + 16, START + 20), RETURN),
            (0xE3500000, 0x979FF100, RETURN, START + 16, RETURN), (0xE0010092, RETURN),
        ):
            self.assertFalse(self.arm(*words).falls, [hex(one) for one in words])

    def test_arm_code_that_does_not_leave_runs_on(self):
        for words in (
            (MOVE,), (RETURN_IF_EQUAL,), (0x08BD8010,), (0x01A0F00E,), (0xE12FFF33,),
            (call(START, START + 0x800),), (jump(START, START + 0x800, 0),), (0xF5D1F000,),
            (jump(START, START + 8), RETURN, MOVE), (jump(START, START + 8, 0), RETURN, MOVE),
            (0xE3500000, 0x908FF100, RETURN, MOVE),
            (0xE3500000, 0x979FF100, RETURN, START + 16, MOVE),
            (0xE35F0000,), (0xE00F0092,), (0xE1C0F0B0,),
        ):
            self.assertTrue(self.arm(*words).falls, [hex(one) for one in words])

    def test_what_arm_code_reads_beside_it_is_told(self):
        for code, away in (
            (0xE59F0008, 16), (0xE51F000C, -4), (0xE58F0008, 16), (0xE5DF0008, 16),
            (0xE28F0010, 24), (0xE24F0010, -8), (0xE28F0C01, 264), (0xE1DF00B8, 16),
            (0xE15F01B0, -8), (0xE1CF00D8, 16), (0xE79F0001, 8), (0xE1A0000F, 8),
            (0xE08F0001, 8), (0xE081000F, 8), (0xE1DF00F8, 16),
        ):
            self.assertEqual(self.arm(code, RETURN).beside, (START + away,), hex(code))

    def test_what_arm_code_keeps_inside_is_not_beside_it(self):
        for words in (
            (0xE59F0000, RETURN, 9), (0xE28F0000, RETURN, 9), (0xE51F0008, RETURN),
            (RETURN, 0xE59F0100), (0xE3A0000F, RETURN), (0xE59000FF, RETURN),
            (0xF59FF100, RETURN), (0xE0000001, RETURN),
        ):
            self.assertEqual(self.arm(*words).beside, (), [hex(one) for one in words])

    def test_thumb_code_that_leaves_does_not_run_on(self):
        for halves in (
            (THUMB_RETURN,), (0xBD10,), (0xE7FE,), (0xE5FF,), (0x4687,),
            (0x4487, 4, 2, THUMB_RETURN, THUMB_RETURN),
        ):
            self.assertFalse(self.thumb(*halves).falls, [hex(one) for one in halves])

    def test_thumb_code_that_does_not_leave_runs_on(self):
        for halves in (
            (0x1C00,), (0xD0FE,), (0xF000, 0xF800), (0x4798,), (0xDF05,), (0xBC10,),
            (0xE000, THUMB_RETURN, 0x1C00), (0xD000, THUMB_RETURN, 0x1C00),
            (0x4487, 0, 0x1C00),
        ):
            self.assertTrue(self.thumb(*halves).falls, [hex(one) for one in halves])

    def test_what_thumb_code_reads_beside_it_is_told(self):
        for code, away in ((0x4801, 8), (0xA001, 8), (0x4678, 4), (0x4478, 4)):
            self.assertEqual(self.thumb(code, THUMB_RETURN).beside, (START + away,), hex(code))
        self.assertEqual(self.thumb(0x4800, THUMB_RETURN, 1, 2).beside, ())
        self.assertEqual(self.thumb(0x1C00, 0x4800, THUMB_RETURN).beside, ())


class NeighbourTest(Bench):
    def check(self, words, functions, first=(ONE, 8, "arm"), placed=()):
        original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        images = [bytearray(original.images["arm9"]) for _ in range(2)]
        for image in images:
            image[ONE - fabric.MAIN:ONE - fabric.MAIN + len(words)] = words
        for start, at in placed:
            data = images[0][start - fabric.MAIN:start - fabric.MAIN + 8]
            images[1][at - fabric.MAIN:at - fabric.MAIN + 8] = data
        told = fabric.facts("arm9", bytes(images[0]), first, (TWO, 8, "arm"))
        fabric.store_facts(self.bench.map, told)
        one, two = (
            replace(original, images=original.images | {"arm9": bytes(image)}) for image in images
        )
        Moves(one, two, functions, self.bench.map).check()

    def moved(self, address, placed, written=False):
        return Function("arm9", address, f"f{address:x}", placed, placed, None, written)

    def refused(self, reason, *arguments, **named):
        with self.assertRaisesRegex(Refused, reason):
            self.check(*arguments, **named)

    def test_a_function_that_reads_beside_it_does_not_move(self):
        words = struct.pack("<4I", 0xE59F0008, RETURN, MOVE, RETURN)
        one, two = self.moved(ONE, FREE), self.moved(TWO, FREE + 8)
        reason = f"f2000200, .* reads what is beside it, at {ONE + 16:#010x}"
        self.refused(reason, words, (one,), placed=[(ONE, FREE)])
        both = [(ONE, FREE), (TWO, FREE + 8)]
        self.refused(reason, words, (one, two), placed=both)

    def test_a_function_that_runs_on_moves_with_the_next_alone(self):
        words = struct.pack("<4I", MOVE, MOVE, MOVE, RETURN)
        one, two = self.moved(ONE, FREE), self.moved(TWO, FREE + 8)
        both = [(ONE, FREE), (TWO, FREE + 8)]
        self.check(words, (one, two), placed=both)
        reason = f"f2000200, .* runs into what follows it, at {TWO:#010x}, and moves alone"
        self.refused(reason, words, (one,), placed=both)
        self.refused(reason, words, (one, replace(two, written=True)), placed=both)
        far = self.moved(TWO, FREE + 0x40)
        self.refused(reason, words, (one, far), placed=[both[0], (TWO, FREE + 0x40)])

    def test_the_function_that_another_runs_into_stays(self):
        arm = struct.pack("<4I", MOVE, MOVE, MOVE, RETURN)
        thumb = struct.pack("<4H", *[0x1C00] * 4) + arm[8:]
        there = [(TWO, FREE)]
        for words, mode in ((arm, "arm"), (thumb, "thumb")):
            first = ONE, 8, mode
            for one in (self.moved(TWO, FREE), self.moved(TWO, FREE, True),
                        self.moved(TWO, TWO, True),
                        replace(self.moved(TWO, FREE, True), entry=TWO)):
                reason = f"f2000208.* is replaced or moved, .* by the function at {ONE:#010x}"
                self.refused(reason, words, (one,), first=first, placed=there)
            self.check(words, (self.moved(TWO, TWO),), first=first)
            self.check(words, (self.moved(ONE, ONE, True), self.moved(TWO, FREE)), placed=there)

    def test_a_function_read_by_its_neighbour_stays(self):
        words = struct.pack("<4I", 0xE59F0004, RETURN, MOVE, RETURN)
        reason = f"f2000208.* is read or entered without a branch by the function at {ONE:#010x}"
        self.refused(reason, words, (self.moved(TWO, FREE, True),), placed=[(TWO, FREE)])
        self.check(words, (self.moved(TWO, TWO),))
