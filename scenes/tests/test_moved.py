import struct
from dataclasses import replace

from player.cartridge import identify
from player.errors import Refused
from player.function import Function
from player.moved import Moves
from tests import fabric
from tests.test_documents import Bench

ONE, TWO, THREE, STILL = (fabric.MAIN + at for at in (0x200, 0x300, 0x400, 0x500))
ONE_AT, TWO_AT, THREE_AT = (fabric.MAIN + at for at in (0x1200, 0x1340, 0x1404))
STUB = fabric.STUB
SIZE = 52


def call(start, target):
    return struct.unpack("<I", fabric.jump(start, target))[0] | 0x01000000


LITERAL = call(ONE + 48, fabric.MAIN + 0x100000)


def body(start, two, two_inside, three, still=STILL):
    return [
        call(start, two), call(start + 4, still), call(start + 8, start + 24),
        call(start + 12, two_inside), two, two | 1, two_inside, start + 28, three, still,
        0xAAAAAAAB, 0xE12FFF1E, LITERAL,
    ]


GOOD = body(ONE_AT, TWO_AT, TWO_AT + 8, STUB)


class MovesTest(Bench):
    def setUp(self):
        super().setUp()
        self.original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        self.original = self.with_code(ONE, body(ONE, TWO, TWO + 8, THREE))
        self.functions = (
            Function("arm9", ONE, "one", ONE_AT, ONE_AT, None, False),
            Function("arm9", TWO, "two", TWO_AT, TWO_AT, None, False),
            Function("arm9", THREE, "three", THREE_AT, STUB, STUB + 32, True),
        )
        self.original = self.with_code(TWO, [1, 2, 3, 0xE12FFF1E])
        self.told = [(ONE, SIZE, "arm"), (TWO, 16, "arm"), (THREE, 16, "arm")]

    def with_code(self, address, words):
        image, at = bytearray(self.original.images["arm9"]), address - fabric.MAIN
        image[at:at + 4 * len(words)] = struct.pack(f"<{len(words)}I", *words)
        return replace(self.original, images=self.original.images | {"arm9": bytes(image)})

    def check(self, words, functions=None, image=None):
        told = image or self.original.images["arm9"]
        fabric.store_facts(self.bench.map, fabric.facts("arm9", told, *self.told))
        original = self.original
        self.original = self.with_code(TWO_AT, [1, 2, 3, 0xE12FFF1E])
        built, self.original = self.with_code(ONE_AT, words), original
        Moves(original, built, functions or self.functions, self.bench.map).check()

    def test_the_original_that_follows_what_moved_is_admitted(self):
        self.check(GOOD)
        self.check([call(ONE_AT, TWO_AT), *GOOD[1:8], THREE_AT, *GOOD[9:]])

    def test_any_other_word_is_refused(self):
        for at, code in (
            (0, call(ONE_AT, TWO_AT + 4)), (0, call(ONE_AT, TWO)), (0, GOOD[0] ^ 0x01000000),
            (0, body(ONE, TWO, TWO + 8, THREE)[0]), (1, call(ONE_AT + 4, STILL + 4)),
            (2, call(ONE_AT + 8, ONE + 24)), (3, call(ONE_AT + 12, TWO + 8)), (4, TWO),
            (4, TWO_AT + 4), (5, TWO_AT), (6, TWO + 8), (7, ONE + 28), (8, THREE),
            (9, STILL + 4), (10, 0xAAAAAAAA), (11, 0xE12FFF1F),
            (12, call(ONE_AT + 48, fabric.MAIN + 0x100000)),
        ):
            words = [*GOOD]
            words[at] = code
            reason = f"one, moved and not written, is not the original at {ONE_AT + 4 * at:#010x}"
            with self.assertRaisesRegex(Refused, reason, msg=(at, hex(code))):
                self.check(words)

    def test_the_whole_size_of_the_map_is_compared_and_no_more(self):
        self.told[0] = ONE, SIZE - 4, "arm"
        self.check([*GOOD[:-1], 0])
        for told, reason in (
            ((ONE, SIZE, "thumb"), "thumb code"), ((ONE, SIZE - 2, "arm"), "thumb code"),
            ((STILL, 4, "arm"), "one, moved and not written, is not in the map"),
        ):
            self.told[0] = told
            with self.assertRaisesRegex(Refused, reason):
                self.check(GOOD)

    def test_a_moved_function_that_keeps_its_entry_is_compared_too(self):
        still = replace(self.functions[0], entry=ONE)
        self.check(GOOD, (still, *self.functions[1:]))
        with self.assertRaisesRegex(Refused, "one, moved and not written, is not the original"):
            self.check([*GOOD[:10], 0, *GOOD[11:]], (still, *self.functions[1:]))

    def test_the_word_after_a_function_is_not_its_own(self):
        self.original = self.with_code(ONE + 36, [TWO + 15, TWO + 16])
        self.check([*GOOD[:9], TWO_AT + 15, TWO + 16, *GOOD[11:]])
        with self.assertRaisesRegex(Refused, f"original at {ONE_AT + 40:#010x}"):
            self.check([*GOOD[:9], TWO_AT + 15, TWO_AT + 16, *GOOD[11:]])

    def test_a_place_out_of_the_rom_is_refused(self):
        for placed in (fabric.MAIN + fabric.ARM9_SIZE - 8, 0x02300000):
            one = replace(self.functions[1], placed=placed, entry=placed)
            with self.assertRaisesRegex(Refused, "two, moved and not written, is not the original"):
                self.check(GOOD, (one,))

    def test_a_map_of_something_else_is_refused(self):
        with self.assertRaisesRegex(Refused, "the map is not that of arm9 in this rom"):
            self.check(GOOD, image=b"else")
        self.told.append(self.told[0])
        with self.assertRaisesRegex(Refused, "a function is listed twice"):
            self.check(GOOD)
        (self.bench.map / "arm9/facts.json").unlink()
        for functions in (self.functions[2:], self.functions):
            with self.assertRaisesRegex(Refused, "cannot be read"):
                Moves(self.original, self.original, functions, self.bench.map)
