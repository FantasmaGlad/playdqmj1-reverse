import struct

from player.explained import TRAP
from tests import fabric
from tests.test_explained import HOLE, RETURN, ExplainedBench, swapped, written
from tests.test_moved import call

END = fabric.FAST + fabric.FAST_SIZE
CALLER, FAST_HELPER, FOREIGN = END, END + 0x20, END + 0x40
HELPER = HOLE + 8
PUSH, POP, NOTHING = 0xE92D4010, 0xE8BD8010, 0xE1A00000
LOAD_NEXT_BUT_ONE = 0xE59F0000
ASTRAY = "calls what is not the start of a function"
CHANGED = "changed and nothing listed explains it"
GROWTH = 0x60


def branch(at, target):
    return call(at, target) & ~0x01000000


class ReachTest(ExplainedBench):
    def setUp(self):
        super().setUp()
        self.move()
        self.told["overlay1"].append((HOLE, 32, "arm"))
        longer = struct.unpack_from("<2I", self.before["arm9"], 0xB68)
        self.put(self.after, "arm9", fabric.MAIN + 0xB68, *(one + GROWTH for one in longer))
        self.after["arm9-itcm"] += bytes(GROWTH)
        self.put(self.after, "overlay1", HOLE, branch(HOLE, CALLER), *[TRAP] * 7)
        self.put(self.after, "overlay1", HELPER, PUSH, NOTHING, POP)
        self.fast(CALLER, NOTHING, RETURN)
        self.functions = *swapped(), written(HOLE, CALLER)

    def fast(self, address, *words):
        self.put(self.after, "arm9-itcm", address, *words)

    def admitted(self):
        self.assertEqual(self.check(self.functions), [])

    def unexplained(self, module="overlay1", at=HELPER):
        self.refused(module, at, CHANGED, self.functions)

    def test_a_helper_called_from_the_fast_code_is_explained(self):
        for words in (
            (call(CALLER, HELPER), RETURN), (branch(CALLER, HELPER),),
            (LOAD_NEXT_BUT_ONE, RETURN, HELPER),
        ):
            self.fast(CALLER, *words)
            self.admitted()

    def test_the_same_helper_without_a_caller_is_refused(self):
        self.unexplained()

    def test_a_call_into_the_middle_of_a_helper_is_refused(self):
        for away in (4, 8):
            self.fast(CALLER, call(CALLER, HELPER + away), RETURN)
            self.refused("arm9-itcm", CALLER, ASTRAY, self.functions)
            self.fast(CALLER, LOAD_NEXT_BUT_ONE, RETURN, HELPER + away)
            self.unexplained()

    def test_a_foreign_word_in_the_fast_code_explains_nothing(self):
        for address in (CALLER + 8, FAST_HELPER, FOREIGN):
            for word in (call(address, HELPER), branch(address, HELPER), HELPER):
                self.fast(address, word)
                self.unexplained()
                self.fast(address, 0)

    def test_a_helper_reached_through_another_of_the_fast_code_is_explained(self):
        self.fast(FAST_HELPER, call(FAST_HELPER, HELPER), RETURN)
        self.unexplained()
        self.fast(CALLER, call(CALLER, FAST_HELPER), RETURN)
        self.admitted()

    def test_the_second_helper_of_a_space_is_a_start_too(self):
        self.put(self.after, "overlay1", HELPER, LOAD_NEXT_BUT_ONE, RETURN, 9, PUSH, POP)
        self.fast(CALLER, call(CALLER, HELPER + 12), RETURN)
        self.admitted()
        self.fast(CALLER, call(CALLER, HELPER + 8), RETURN)
        self.refused("arm9-itcm", CALLER, ASTRAY, self.functions)

    def test_the_fast_code_of_an_overlay_names_nothing_in_another(self):
        self.told["overlay0"] = [(HOLE, 32, "arm")]
        self.fast(CALLER, call(CALLER, HELPER), RETURN)
        self.put(self.after, "overlay0", HOLE, branch(HOLE, FAST_HELPER), *[TRAP] * 7)
        self.put(self.after, "overlay0", HELPER, PUSH, POP)
        self.fast(FAST_HELPER, NOTHING, RETURN)
        self.functions = *self.functions, written(HOLE, FAST_HELPER, "overlay0")
        self.unexplained("overlay0")
        self.fast(FAST_HELPER, call(FAST_HELPER, HELPER), RETURN)
        self.admitted()
