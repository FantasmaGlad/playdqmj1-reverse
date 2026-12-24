from __future__ import annotations

import unittest

from batching.cut import cut_of
from batching.errors import Refused
from batching.headers import declarations_of
from batching.listing import Images, Line
from batching.model import model_of
from batching.page import Pages
from batching.tree import Tree
from tests.needs import tools_only
from tests.sample import RETURN, ZERO, Sample, call

START = 0x02184B40
ARM9 = 0x02000000
NOTHING = 0xE1A00000
VARIABLE = 0x02100000


def pool(register: int, far: int) -> int:
    return 0xE59F0000 | register << 12 | far


class Lines(unittest.TestCase):
    def test_a_branch_reads_its_target_and_its_kind(self) -> None:
        self.assertEqual(Line(0x100, 0xEAFFFFFE, "b\t100").target, 0x100)
        self.assertEqual(Line(0x100, 0x0A000001, "beq\t10c").target, 0x10C)
        self.assertTrue(Line(0x100, 0xEB000000, "bl\t108").is_call)
        self.assertFalse(Line(0x100, 0xEB000000, "bl\t108").leaves)
        self.assertEqual(Line(0x100, 0xFB000000, "blx\t10a").target, 0x10A)

    def test_what_leaves_a_function(self) -> None:
        for text, leaves in (
            ("bx\tlr", True), ("pop\t{r4, pc}", True), ("ldm\tsp!, {r0, pc}", True), ("mov\tpc, r0", True), ("ldr\tpc, [r1]", True),
            ("pop\t{r4, r5}", False), ("cmp\tpc, r0", False), ("mov\tr0, r1", False),
        ):
            with self.subTest(text):
                self.assertEqual(Line(0, 0xE0000000, text).leaves, leaves)

    def test_a_literal_is_read_both_ways(self) -> None:
        self.assertEqual(Line(0x100, 0xE59F0010, "").literal, 0x118)
        self.assertEqual(Line(0x100, 0xE51F0010, "").literal, 0xF8)
        self.assertEqual(Line(0x100, 0xE59F0FF0, "").literal, 0x10F8)
        self.assertEqual(Line(0x100, 0xE1DF01B4, "").literal, 0x11C)
        self.assertIsNone(Line(0x100, 0xE5910010, "").literal)


@tools_only
class Listings(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def listing(self, words: list[int], **more: object):
        place = self.sample.function("overlay1", START, words=words, **more)
        game = self.sample.game()
        return Images(self.sample.images, game).listings([game.function(place)])[place]

    def test_code_and_literals_are_told_apart(self) -> None:
        found = self.listing([pool(0, 4), 0x0AFFFFFF, RETURN, VARIABLE])
        self.assertEqual(sorted(found.reached), [START, START + 4, START + 8])
        self.assertEqual(found.literals, {START + 12: VARIABLE})

    def test_a_word_that_nothing_reaches_is_refused_until_the_map_names_it(self) -> None:
        words = [ZERO, RETURN, NOTHING]
        with self.assertRaisesRegex(Refused, "does not say what 0x02184b48 holds"):
            self.listing(words)
        island = {"unreached": [{"address": f"{START + 8:#010x}", "size": 4, "name": "padding"}]}
        self.sample = Sample(self)
        self.assertEqual(len(self.listing(words, flow=island).reached), 2)

    def test_a_reached_word_called_unreached_is_refused(self) -> None:
        island = {"unreached": [{"address": f"{START + 4:#010x}", "size": 4, "name": "padding"}]}
        with self.assertRaisesRegex(Refused, "0x02184b44"):
            self.listing([ZERO, RETURN], flow=island)

    def test_a_table_of_branches_gives_the_code_of_its_cases(self) -> None:
        jump = {"jumps": [{"address": f"{START:#010x}", "cases": 2, "first": f"{START + 8:#010x}", "lowest": 0}]}
        found = self.listing([0x908FF100, RETURN, 0xEA000000, 0xEAFFFFFC, RETURN], flow=jump)
        self.assertEqual(found.tables, {START: (START + 16, START + 4)})
        self.assertEqual(sorted(found.reached), [START, START + 4, START + 16])

    def test_an_image_of_another_game_is_refused(self) -> None:
        place = self.sample.function("overlay1", START)
        game = self.sample.game()
        (self.sample.images / "overlay1.bin").write_bytes(bytes(8))
        with self.assertRaisesRegex(Refused, "not the module that the map describes"):
            Images(self.sample.images, game).listings([game.function(place)])


@tools_only
class Models(unittest.TestCase):
    def model(self, bodies: list[list[int]], **more: object):
        sample, places, calls = Sample(self), [], more.get("calls", [[]] * len(bodies))
        sample.function("arm9", ARM9, 8)
        sample.function("arm9", ARM9 + 8, 8)
        for rank, words in enumerate(bodies):
            places.append(sample.function("overlay1", START + 0x100 * rank, words=words, body="same", calls=calls[rank]))
        cut, game = sample.cut(), sample.game()
        return model_of(game, Images(sample.images, game), cut.group(places[0]))

    def test_calls_and_literals_that_differ_become_columns(self) -> None:
        bodies, calls = [], []
        for rank in range(2):
            at, target = START + 0x100 * rank, ARM9 + 8 * rank
            bodies.append([call(at, target), pool(0, 4), pool(1, 4), RETURN, 5 + rank, 7])
            calls.append([("arm9", target)])
        model = self.model(bodies, calls=calls)
        self.assertEqual([(slot.kind, slot.offsets) for slot in model.slots], [("function", (0,)), ("constant", (16,))])
        self.assertEqual(model.rows, ((("arm9", ARM9), (None, 5)), (("arm9", ARM9 + 8), (None, 6))))

    def test_two_places_with_the_same_values_are_one_column(self) -> None:
        bodies = [[pool(0, 4), pool(1, 4), RETURN, 5 + rank, 5 + rank] for rank in range(3)]
        model = self.model(bodies)
        self.assertEqual([(slot.kind, slot.offsets) for slot in model.slots], [("constant", (12, 16))])

    def test_the_same_call_from_two_places_is_no_column(self) -> None:
        bodies = [[call(START + 0x100 * rank, ARM9), RETURN] for rank in range(2)]
        self.assertEqual(self.model(bodies, calls=[[("arm9", ARM9)]] * 2).slots, ())

    def test_a_pointer_takes_the_module_that_the_map_gives(self) -> None:
        for kind in ("reads", "writes"):
            sample, places = Sample(self), []
            for rank in range(2):
                cell = {kind: [{"module": "overlay2", "address": f"{START + 4 * rank:#010x}"}]}
                words = [pool(0, 0), RETURN, START + 4 * rank]
                places.append(sample.function("overlay1", START + 0x100 * rank, words=words, body="same", **cell))
            cut, game = sample.cut(), sample.game()
            model = model_of(game, Images(sample.images, game), cut.group(places[0]))
            with self.subTest(kind):
                self.assertEqual(model.rows, ((("overlay2", START),), (("overlay2", START + 4),)))

    def test_another_instruction_is_refused(self) -> None:
        with self.assertRaisesRegex(Refused, "neither a call nor a literal"):
            self.model([[ZERO, RETURN], [NOTHING, RETURN]])


class Headers(unittest.TestCase):
    def declared(self, text: str) -> dict[str, tuple[str, bool]]:
        sample = Sample(self)
        sample.write("tree/include/game.h", text)
        return {name: (each.shown, each.is_function) for name, each in declarations_of(sample.tree).items()}

    def test_functions_and_variables_are_read_and_types_are_not(self) -> None:
        text = (
            '#include "types.h"\n#define COUNT 8\nstruct one {\n\tu8 a;\n};\nSIZE_IS(struct one, 1);\ntypedef u8 (*run)(int);\n'
            "extern struct one ones[COUNT];\nextern const struct one *first;\nextern void (*const table[2])(int);\n"
            "static inline int two(void)\n{\n\treturn 2;\n}\n\nvoid three(int a,\n\t   u8 b);\nstruct one four(void);\n"
        )
        self.assertEqual(self.declared(text), {
            "ones": ("extern struct one ones[COUNT];", False), "first": ("extern const struct one *first;", False),
            "table": ("extern void (*const table[2])(int);", False), "three": ("void three(int a, u8 b);", True),
            "four": ("struct one four(void);", True),
        })

    def test_a_brace_too_many_or_too_few_is_refused(self) -> None:
        for text, cause in (("struct a {\n", "game.h:2: a brace is not closed"), ("int a;\n}\n", "game.h:2: a brace closes nothing")):
            with self.subTest(text), self.assertRaisesRegex(Refused, cause):
                self.declared(text)

    def test_two_declarations_that_differ_are_refused(self) -> None:
        with self.assertRaisesRegex(Refused, "a is declared otherwise"):
            self.declared("int a(int);\nint a(void);\n")


class Trees(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.function("arm9", ARM9)

    def test_a_wrong_list_of_symbols_names_its_line(self) -> None:
        self.sample.plant_tree({}, {})
        for text, cause in (
            ("one 2000000\n", "arm9.sym:1: write"), ("two 0x02000008\none 0x02000000\n", "arm9.sym:2: .*order"),
            ("one 0x02000000\none 0x02000008\n", "arm9.sym:2: one is already at"),
            ("one 0x02000000\ntwo 0x02000000\n", "arm9.sym:2: .*already named one"), ("one 0x02000000", "no line break"),
        ):
            self.sample.write("tree/rom/eur/arm9.sym", text)
            with self.subTest(text), self.assertRaisesRegex(Refused, cause):
                Tree(self.sample.tree, self.sample.game())

    def test_a_copy_leaves_no_trace(self) -> None:
        tree = self.sample.plant_tree({}, {
            "battle/a.c": "int a;\n", "build/a.o": "", ".git/HEAD": "", "code/x.c": "", "proof/arm9.json": "", "site/x": "",
            "objects.lock": "", ".gitignore": "build/\n",
        })
        target = self.sample.root / "copy"
        tree.copy(target, frozenset(("objects.lock",)))
        found = sorted(str(path.relative_to(target)) for path in target.rglob("*") if path.is_file())
        lists = [f"rom/eur/{name}" for name in sorted(path.name for path in (self.sample.tree / "rom/eur").iterdir())]
        self.assertEqual(found, [".gitignore", "Makefile", "battle/a.c", "include/types.h", *lists])
        self.assertEqual(len({path.stat().st_mtime_ns for path in [target, *target.rglob("*")]}), 1)

    def test_a_link_is_refused(self) -> None:
        tree = self.sample.plant_tree({}, {})
        (self.sample.tree / "link").symlink_to("/etc/passwd")
        with self.assertRaisesRegex(Refused, "not a plain file"):
            list(tree.files())


@tools_only
class Written(unittest.TestCase):
    def test_the_objects_say_what_is_written(self) -> None:
        sample = Sample(self)
        first, second = sample.function("arm9", ARM9), sample.function("overlay1", START)
        text = "int one(void);\nint two(void);\nstatic int aid(void)\n{\n\treturn 1;\n}\nint one(void)\n{\n\treturn aid();\n}\n"
        symbols = {"arm9": [("one", ARM9)], "overlay1": [("two", START)]}
        tree = sample.plant_tree(symbols, {"battle/one.c": text})
        self.assertEqual({place: str(each.source) for place, each in tree.written().items()}, {first: "battle/one.c"})
        sample.write("tree/battle/one.c", f"{text}int two(void)\n{{\n\treturn 2;\n}}\n")
        with self.assertRaisesRegex(Refused, "holds functions of arm9 and of overlay1"):
            tree.written()
        sample.write("tree/battle/one.c", "int one(void)\n{\n")
        with self.assertRaisesRegex(Refused, "exit status 2"):
            tree.written()
        self.assertEqual(second, ("overlay1", START))

    def test_an_object_without_source_and_a_variable_write_nothing(self) -> None:
        sample = Sample(self)
        first = sample.function("arm9", ARM9)
        sample.function("arm9", ARM9 + 8)
        symbols = {"arm9": [("one", ARM9), ("two", ARM9 + 8)]}
        text = "int one(void);\nint one(void)\n{\n\treturn 1;\n}\n"
        tree = sample.plant_tree(symbols, {"battle/one.c": f"{text}int two = 3;\n", "battle/gone.c": text.replace("one", "two")})
        self.assertEqual([str(each.source) for each in tree.written().values()], ["battle/gone.c", "battle/one.c"])
        (sample.tree / "battle/gone.c").unlink()
        self.assertTrue((sample.tree / "build/battle/gone.o").is_file())
        self.assertEqual(list(tree.written()), [first])


@tools_only
class PagesOfAFunction(unittest.TestCase):
    def test_a_page_holds_what_a_writer_reads(self) -> None:
        sample = Sample(self)
        callee = sample.function("arm9", ARM9, flow={"arguments": ["r0", "r1"], "result": ["u8"], "result_read": "yes"})
        access = {
            "at": f"{START + 8:#010x}", "base": {"kind": "fixed", "module": "arm9", "address": f"{VARIABLE:#010x}"}, "steps": [504],
            "offset": "0x1dd", "width": 1, "signed": False, "write": False,
        }
        words = [call(START, ARM9), pool(0, 4), 0xE5D001DD, RETURN, VARIABLE]
        place = sample.function("overlay1", START, words=words, calls=[callee], accesses=[access])
        symbols = {"arm9": [("take", ARM9), ("fighters", VARIABLE)]}
        header = "u8 take(int a, int b);\nextern struct fighter fighters[8];\n"
        tree = sample.plant_tree(symbols, {"include/game.h": header, "code/overlay1/0x02184b40.c": "#pragma x\n\nint F;\n"})
        game = tree.game
        cut = cut_of(game, sample.pilot)
        listing = Images(sample.images, game).listings([game.function(place)])[place]
        text = Pages(game, cut, tree, sample.tree / "code").page(listing, None, cut.batches[-1], True)
        for expected in (
            "known_02184b40  overlay1 0x02184b40  20 bytes  level 1", "u8 take(int a, int b);  [arm9 0x02000000]",
            "receives r0, r1; leaves u8 in r0, read by a caller: yes", "fighters[0x1f8*]: +0x1dd u8 r",
            "include/game.h: extern struct fighter fighters[8];", "=0x2100000 fighters", "; take", "CALLED by nothing in the map", "int F;",
        ):
            with self.subTest(expected):
                self.assertIn(expected, text)
        self.assertNotIn("#pragma", text)
