import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from player import cli
from player.built import open_built
from player.cartridge import Cartridge, identify
from player.errors import Refused
from player.exclusion import DEAD, FILES, ROM, STACK, TAIL, load_exclusions
from player.instant import Condition, load_instants
from player.scene import EXCLUSIONS, MOST_FRAMES, load
from tests import fabric

LIBRARY = Path(__file__).resolve().parents[1] / "library"


def excluded(**changes):
    kept = {"name": "one", "module": "arm9", "address": "0x02100000", "bytes": 4,
            "rule": FILES, "proof": "Because."}
    return {key: value for key, value in (kept | changes).items() if value is not None}


class Bench(unittest.TestCase):
    workbench = fabric.Workbench

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.bench = self.workbench(Path(holder.name))


class SceneTest(Bench):
    def refused(self, document, reason):
        with self.assertRaisesRegex(Refused, reason):
            load(self.bench.store(document, "made-up"))

    def test_a_scene_is_read_step_by_step(self):
        scene = load(self.bench.store(fabric.scene()))
        self.assertEqual((scene.frames, scene.checkpoints, len(scene.steps)), (15, 6, 6))
        self.assertEqual((scene.steps[0].press, scene.steps[1].touch), (("a",), (4, 5)))

    def test_check_reads_a_scene_alone(self):
        path, out = self.bench.store(fabric.scene()), io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["check", str(path)]), 0)
        told = "scene=made-up start=state frames=15 checkpoints=6 exclusions=0\n"
        self.assertEqual(out.getvalue(), told)
        path.write_text("{")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["check", str(path)]), 1)

    def test_a_faulty_scene_is_refused(self):
        step = {"frames": 1}
        for changes, reason in (
            ({"schema": 2}, "schema: expected an integer"),
            ({"schema": True}, "schema: expected an integer"),
            ({"start": None}, "start is missing"), ({"picture": "x"}, "picture is unknown"),
            ({"rom": "AB"}, "rom: expected a sha256"),
            ({"name": "Two words"}, "name: expected a name"),
            ({"start": {"kind": "boot", "sha256": "0" * 64}}, "a boot has none"),
            ({"start": {"kind": "state"}}, "a boot has none"),
            ({"start": {"kind": "film"}}, "expected one of"),
            ({"steps": [{"frames": 0}]}, r"steps\[0\].frames: expected an integer from 1"),
            ({"steps": [{"frames": 1.0}]}, "expected an integer"),
            ({"steps": "none"}, "expected a list"),
            ({"steps": [step | {"press": ["z"]}]}, "expected one of a, b"),
            ({"steps": [step | {"press": ["a", "a"]}]}, "named twice"),
            ({"steps": [step | {"touch": [256, 0]}]}, "from 0 to 255"),
            ({"steps": [step | {"record": "view"}]}, "expected true or false"),
            ({"steps": [{"repeat": 2, "steps": [{"repeat": 2, "steps": [step]}]}]}, "is missing"),
            ({"steps": [{"repeat": 11, "steps": [{"frames": 3600}]}]}, f"more than {MOST_FRAMES} frames"),
            ({"steps": [{"repeat": 1000, "steps": [step | {"record": True}] * 2}]}, "1000 checkpoints"),
            ({"reaches": [{"module": "arm7", "address": "0x02000000"}]}, "expected one of arm9"),
            ({"reaches": [{"module": "arm9", "address": "0x2000000"}]}, "expected an address"),
            ({"reaches": [{"module": "arm9", "address": "0x02000000"}] * 2}, "repeated"),
            ({"exclusions": ["unproven"]}, "expected one of"),
            ({"exclusions": ["main-stack"] * 2}, "repeated"),
            ({"expected": ["0" * 64]}, "6 checkpoints, 1 expected"),
            ({"expected": ["0"]}, "sha256"),
        ):
            self.refused(fabric.scene(**changes), reason)

    def test_an_object_stays_in_the_memory_of_its_module(self):
        one = {"name": "x", "module": "arm9", "address": "0x023ffffe", "bytes": 4}
        self.refused(fabric.scene(objects=[one]), "out of the memory of arm9")
        self.refused(fabric.scene(objects=[one | {"address": "0x02000000"}] * 2), "repeated")

    def test_a_scene_bears_the_name_of_its_file(self):
        self.refused(fabric.scene("another"), "the scene is named another")

    def test_a_broken_file_is_refused_with_its_line(self):
        path = self.bench.directory / "made-up.json"
        for text, reason in (
            ('{\n"schema": 1\n"name": 2}', "made-up.json:3: "),
            ('{"schema": 1, "schema": 1}', "key repeated: schema"),
            ("[" * 100_000, "nested too deep"), (" " * (257 << 10), "more than"),
            ("[]", "expected an object"),
        ):
            path.write_text(text)
            with self.assertRaisesRegex(Refused, reason):
                load(path)
        path.write_bytes(b"\xff")
        with self.assertRaisesRegex(Refused, "utf-8"):
            load(path)
        with self.assertRaisesRegex(Refused, "cannot be read"):
            load(self.bench.directory / "absent.json")


class ExclusionTest(Bench):
    def read(self, *entries):
        document = {"schema": 1, "exclusions": list(entries)}
        return load_exclusions(self.bench.store(document, "exclusions"))

    def test_every_rule_reads_its_own_parameter(self):
        for rule, size, given, expected in (
            (ROM, 4, {"offset": 0x15E}, 0x15E), (TAIL, 8, {}, None), (FILES, 8, {}, None),
        ):
            found = self.read(excluded(rule=rule, bytes=size, **given))
            self.assertEqual(found["one"].parameter, expected, rule)
        stack = {"rule": STACK, "module": "arm9-dtcm", "address": "0x027e0100"}
        for pointer, expected in (("interrupts", None), ("0x0207860c", 0x0207860C)):
            found = self.read(excluded(pointer=pointer, **stack))
            self.assertEqual(found["one"].parameter, expected)

    def test_a_stack_and_its_dead_words_are_the_only_two_on_one_place(self):
        stack = {"module": "arm9-dtcm", "address": "0x027e0100", "pointer": "0x0207860c"}
        whole, dead = excluded(rule=STACK, **stack), excluded(name="two", rule=DEAD, **stack)
        self.assertEqual(len(self.read(whole, dead)), 2)
        for other in (
            dead | {"pointer": "0x02078610"}, dead | {"bytes": 16}, dead | {"rule": STACK},
        ):
            with self.assertRaisesRegex(Refused, "overlap"):
                self.read(whole, other)

    def test_a_faulty_exclusion_is_refused(self):
        for changes, reason in (
            ({"proof": None}, "proof is missing"), ({"proof": " "}, "expected a text"),
            ({"bytes": 65540}, "from 4 to 65536"), ({"rule": "any"}, "expected one of"),
            ({"offset": 1}, "offset goes with the rule rom"), ({"rule": ROM}, "offset goes with"),
            ({"rule": ROM, "offset": 0x1FE}, "from 0 to 508"), ({"rule": TAIL}, "from 8 to 1024"),
            ({"rule": FILES, "address": "0x02100002"}, "whole words"),
            ({"rule": STACK, "pointer": "interrupts"}, "covers the fast data"),
            ({"rule": STACK, "pointer": "0x04000000", "module": "arm9-dtcm",
              "address": "0x027e0100"}, "no memory of the ARM9"),
        ):
            with self.assertRaisesRegex(Refused, reason):
                self.read(excluded(**changes))

    def test_exclusions_neither_repeat_nor_overlap(self):
        for other, reason in (
            (excluded(address="0x02200000"), "repeated"),
            (excluded(name="two", bytes=8, address="0x020ffffc"), "overlap"),
            (excluded(name="two", module="overlay1", address="0x02200000", bytes=8), None),
        ):
            if reason is None:
                self.assertEqual(len(self.read(excluded(), other)), 2)
                continue
            with self.assertRaisesRegex(Refused, reason):
                self.read(excluded(), other)


class InstantTest(Bench):
    def read(self, **changes):
        rest = {"name": "one", "address": "0x02000010", "mask": "0x00000003", "value": "0x00000001",
                "proof": "Because."}
        point = {"address": "0x02000004", "proof": "Because."}
        document = {"schema": 1, "point": point, "rest": [rest | changes]}
        return load_instants(self.bench.store(document, "instants"))

    def test_the_order_tells_the_instruction_and_each_condition(self):
        found = self.read()
        self.assertEqual(found.rest, (Condition(0x02000010, 3, 1),))
        self.assertEqual(found.order(), "await 02000004 1 02000010 00000003 00000001")

    def test_a_faulty_condition_is_refused(self):
        for changes, reason in (
            ({"address": "0x02000012"}, "a whole word"), ({"address": "0x027e0000"}, "a whole word"),
            ({"mask": "0x00000000"}, "out of the mask"), ({"value": "0x00000004"}, "out of the mask"),
            ({"proof": ""}, "expected a text"), ({"name": "Two words"}, "expected a name"),
        ):
            with self.assertRaisesRegex(Refused, reason):
                self.read(**changes)

    def test_the_known_instants_are_those_of_the_kit(self):
        found = load_instants()
        self.assertEqual(found.point, 0x02004058)
        self.assertEqual(found.rest, (
            Condition(0x02078638, 0xFFFFFFFF, 0), Condition(0x0207864C, 0xFFFFFFFF, 0x027E0060),
            Condition(0x02078840, 1, 0), Condition(0x0207A490, 0x310, 0),
        ))


class LibraryTest(unittest.TestCase):
    def test_every_scene_is_valid_and_ends_on_a_checkpoint(self):
        scenes = [load(path) for path in sorted(LIBRARY.glob("*.json"))]
        self.assertTrue(scenes)
        for scene in scenes:
            self.assertTrue(scene.steps[-1].record, scene.name)

    def test_every_exclusion_serves_a_scene(self):
        used = {one.name for path in LIBRARY.glob("*.json") for one in load(path).exclusions}
        self.assertEqual(used, set(load_exclusions(EXCLUSIONS)))


    def test_the_fast_data_are_compared_but_for_named_places(self):
        aside = sorted(
            (one.name, one.span.address, one.span.address + one.span.size)
            for one in load_exclusions(EXCLUSIONS).values() if one.span.module == "arm9-dtcm"
        )
        self.assertEqual(aside, [
            ("interrupt-stack", 0x027E3B84, 0x027E3F7C), ("main-stack", 0x027E0084, 0x027E3B7C),
            ("main-stack-dead", 0x027E0084, 0x027E3B7C),
        ])

    def test_the_named_objects_are_the_known_ones(self):
        found = {
            (one.name, one.span.module, one.span.address, one.span.size)
            for path in LIBRARY.glob("*.json") for one in load(path).objects
        }
        self.assertEqual(found, {
            ("random", "arm9", 0x0209A764, 8), ("fighters", "overlay1", 0x0221D2BC, 0x1300),
        })


class CartridgeTest(Bench):
    def opened(self, data):
        self.bench.rom.write_bytes(data)
        return identify(self.bench.rom, fabric.digest(data))

    def test_the_modules_are_cut_out_of_the_rom(self):
        found = self.opened(fabric.rom())
        self.assertEqual(len(found.images["arm9"]), fabric.ARM9_SIZE)
        self.assertEqual(found.images["arm9-itcm"], fabric.filler(2, fabric.FAST_SIZE))
        self.assertEqual(found.images["overlay2"], fabric.filler(12, fabric.OVERLAY_SIZE))

    def test_another_rom_is_refused(self):
        with self.assertRaisesRegex(Refused, "expected the rom"):
            identify(self.bench.rom, "0" * 64)

    def test_a_rom_that_lies_is_refused(self):
        table = fabric.TABLE_AT
        for at, value, reason in (
            (0x28, 0x02000004, "not at 0x02000000"), (0x2C, 0x7FFFFFFF, "out of the rom"),
            (0x54, 64, "expected 3 overlays"), (0x50, 0x7FFFFFF0, "out of the rom"),
            (table + 28, 1 << 24, "not described"), (table + 24, 9, "has no file"),
            (table + 32, 2, "not described"), (table + 8, 0x1000, "not the size of its file"),
            (table + 4, 0x023FFFFF, "not described"), (fabric.ARM9_AT + 0xB68, 0, "not listed"),
            (fabric.ARM9_AT + fabric.ARM9_SIZE + 0x60, 0x02000000, "block of arm9-itcm"),
            (fabric.ARM9_AT + fabric.ARM9_SIZE + 0x70, 0x1C, "bytes of no memory"),
        ):
            data = fabric.rom()
            data[at:at + 4] = value.to_bytes(4, "little")
            with self.assertRaisesRegex(Refused, reason):
                self.opened(data)

    def test_an_overlay_is_loaded_when_its_first_page_is_there(self):
        found, main = self.opened(fabric.rom()), bytearray(0x400000)
        image = found.images["overlay2"]
        always = "arm9", "arm9-itcm"
        for size, loaded in ((len(image), (*always, "overlay2")), (8, always)):
            main[0x184B40:0x184B40 + len(image)] = image[:size].ljust(len(image), b"\0")
            self.assertEqual(found.loaded({"main": bytes(main)}), loaded)

    def test_an_empty_or_short_file_is_refused(self):
        for data in (b"", b"x" * 100):
            with self.assertRaises(Refused):
                self.opened(data)


class BuiltTest(Bench):
    def opened(self, **changes):
        original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        return open_built(self.bench.build(listing=changes), original, self.bench.map)

    def test_a_listing_that_tells_the_rom_is_admitted(self):
        self.assertEqual([one.name for one in self.opened().functions], ["first", "second"])

    def test_a_listed_write_that_nothing_explains_is_refused(self):
        original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        path, address = self.bench.build(), fabric.OVERLAY_BASE + 0x1200
        held, told = bytearray(path.read_bytes()), json.loads(path.with_suffix(".json").read_text())
        at = fabric.OVERLAYS_AT + 0x200 + 0x1200
        held[at:at + 4] = fabric.HOOK
        told["writes"].append(fabric.write("overlay0", address, fabric.HOOK))
        path.write_bytes(held)
        path.with_suffix(".json").write_text(json.dumps(told | {"built": fabric.digest(held)}))
        with self.assertRaisesRegex(Refused, f"overlay0 {address:#010x} is changed and nothing"):
            open_built(path, original, self.bench.map)

    def test_a_counter_comes_after_the_fast_code_and_what_is_set_to_zero(self):
        original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        self.assertEqual(original.fast_code_end, fabric.PLACED)
        self.assertEqual(replace(original, zeroed=(8, 32)).fast_code_end, fabric.PLACED + 8)
        with mock.patch.object(Cartridge, "fast_code_end", fabric.COUNTER):
            self.opened()
        refused = self.assertRaisesRegex(Refused, "first: the counter .* place of the original")
        with mock.patch.object(Cartridge, "fast_code_end", fabric.COUNTER + 4), refused:
            self.opened()

    def test_a_listing_that_does_not_tell_the_rom_is_refused(self):
        _, told = fabric.built()
        writes, functions = told["writes"], told["functions"]
        blind = [one | {"counter": None} for one in functions]
        extra = fabric.write("arm9", fabric.MAIN + 0x300, b"\x00")
        ticks, at = fabric.write("arm9", fabric.TICKS, bytes(4)), f"{fabric.TICKS:#010x}"
        crossed = [functions[k] | {"counter": functions[1 - k]["counter"]} for k in (0, 1)]
        place, astray_at = fabric.MAIN + 0x200, fabric.PLACED_TWO + 4
        same = {"placed": functions[0]["placed"]}
        anew = {"entry": functions[1]["placed"]}
        astray_place = dict.fromkeys(("entry", "placed"), f"{astray_at:#010x}")
        idle = fabric.function("arm9", place, "idle", place, fabric.STUB + 28)
        astray = fabric.function(
            "arm9", place, "astray", fabric.PLACED_TWO, None, written=False, entry=astray_at,
        )
        for changes, reason in (
            ({"writes": writes[1:]}, "the listing is not the rom at arm9 0x02000100"),
            ({"writes": writes[:3] + writes[4:]}, "the listing is not the rom at overlay1"),
            ({"writes": writes[:2] + writes[3:], "functions": blind}, "the rom at arm9-itcm"),
            ({"writes": [*writes, extra]}, "the listing is not the rom at arm9 0x02000300"),
            ({"writes": [*writes, writes[0]]}, "overlap"), ({"writes": []}, "expected a list of 1"),
            ({"writes": [*writes, fabric.write("overlay1", 0x02200000, b"\x01")]}, "out of the module"),
            ({"writes": [extra | {"bytes": "0"}]}, "expected bytes"),
            ({"rom": "0" * 64}, "built from the rom"),
            ({"built": "0" * 64}, "expected the rom"), ({"functions": []}, "expected a list of 1"),
            ({"functions": functions * 2}, "listed twice"), ({"schema": 2}, "schema"),
            ({"functions": [functions[0] | {"address": "0x02300000"}]}, "first is out of arm9"),
            ({"functions": [functions[0] | {"entry": "0x02000200"}]}, "does not lead to its code"),
            ({"functions": [functions[0] | {"entry": "0x04000000"}]}, "no memory of the ARM9"),
            ({"functions": [{k: v for k, v in functions[0].items() if k != "entry"}]}, "is missing"),
            ({"functions": [functions[0] | {"counter": "0x01ff8042"}]}, "whole word"),
            ({"functions": [functions[0] | {"counter": "0x04000000"}]}, "no memory of the ARM9"),
            ({"functions": [functions[0] | {"counter": "0x02200000"}]}, "is in no write"),
            ({"functions": [functions[0] | {"counter": "0x01ff8040"}]}, "does not start at zero"),
            ({"functions": crossed}, "does not lead to its code"),
            ({"functions": [*functions, idle]}, "idle has its entry at 0x02000200, which does not"),
            ({"functions": [functions[0], astray]}, "astray has its entry at 0x01ff8074"),
            ({"functions": [functions[0], functions[1] | same]}, "a place is listed twice"),
            ({"functions": [functions[0], blind[1] | anew]}, "second has a new entry and no counter"),
            ({"functions": [functions[0], blind[1] | anew | {"written": False} | astray_place]},
             "second, moved and not written, is not the original at 0x01ff8074"),
            ({"writes": [*writes, ticks], "functions": [functions[0] | {"counter": at}]},
             f"the counter at {at} is in a place of the original"),
        ):
            with self.assertRaisesRegex(Refused, reason, msg=str(changes)[:80]):
                self.opened(**changes)


    def test_two_overlays_place_a_function_at_one_address(self):
        functions, at = fabric.built()[1]["functions"], fabric.OVERLAY_BASE
        path = self.bench.map / "overlay1/facts.json"
        told = json.loads(path.read_text())
        told["functions"].append({"address": f"{at:#010x}", "size": 8, "mode": "arm"})
        fabric.store_facts(self.bench.map, told)
        twins = [fabric.function(f"overlay{rank}", at, f"twin_{rank}", at, None, written=False) for rank in (0, 1)]
        self.assertEqual(len(self.opened(functions=[*functions, *twins]).functions), len(functions) + 2)
        astray = twins[1] | {"placed": functions[0]["placed"]}
        with self.assertRaisesRegex(Refused, "a place is listed twice"):
            self.opened(functions=[*functions, astray])


class WholeRomTest(Bench):
    def opened(self, at=0, data=b"", sealed=True):
        original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        path = self.bench.build()
        held = bytearray(path.read_bytes())
        held[at:at + len(data)] = data
        path.write_bytes(fabric.seal(held) if sealed else held)
        told = json.loads(path.with_suffix(".json").read_text()) | {"built": fabric.digest(held)}
        path.with_suffix(".json").write_text(json.dumps(told))
        return open_built(path, original, self.bench.map)

    def test_a_rom_that_differs_out_of_the_modules_is_refused(self):
        moved, last = 0x200, fabric.LAST_FILE_AT + 0x200
        footer = fabric.ARM9_AT + len(fabric.program(b"")) + fabric.FAST_SIZE + fabric.ADDED_SIZE
        data_at = fabric.ARM9_AT + fabric.ARM9_SIZE + fabric.FAST_SIZE + fabric.ADDED_SIZE
        for at, data, reason in (
            (0x0C, b"evil", "the header differs"), (0x3FF0, b"evil", "the header differs"),
            (0x15E, b"\0\0", "the checksum of the header"),
            (footer, b"evil", "the end of the program"),
            (fabric.ARM7_AT + moved + 40, b"evil", "the program of the ARM7"),
            (fabric.NAMES_AT + moved, b"evil", "the name table"), (last + 9, b"evil", "file 3"),
            (fabric.TITLE_AT + moved + 0x800, b"evil", "the title"),
            (fabric.TABLE_AT + moved + 12, b"\0\5", "the overlay table"),
            (last - 16, b"evil", "bytes of no part of the rom before file 3"),
            (last + fabric.LAST_FILE_SIZE, b"evil", "does not end with its last file"),
            (fabric.FILES_AT + moved + 28, (last + 0x80).to_bytes(4, "little"), "does not end with"),
            (0x80, (last + 0x80).to_bytes(4, "little"), "does not end with"),
            (0x3C, b"\x20", "the header differs"), (0x30, b"\0\0\0\0", "covers another part"),
            (data_at, b"evil", "the fast data differ"),
            (data_at + 0x28, b"\4", "the fast data differ"),
            (fabric.TABLE_AT + moved + 4, b"\x50", "overlay0 has changed size or place"),
            (0x18400, bytes(16), "has not the size of the original"),
        ):
            with self.subTest(reason, at=at), self.assertRaisesRegex(Refused, reason):
                self.opened(at, data, sealed=at != 0x15E)

    def test_files_are_all_further_by_the_same_distance(self):
        original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        held, told = fabric.built()
        held = bytearray(held)
        at, size = fabric.LAST_FILE_AT + 0x200, fabric.LAST_FILE_SIZE
        held[at:at + size + 16] = b"\xff" * 16 + held[at:at + size]
        table = fabric.FILES_AT + 0x200 + 24
        ends = at + 16, at + 16 + size
        held[table:table + 8] = b"".join(one.to_bytes(4, "little") for one in ends)
        held[0x80:0x84] = (at + 16 + size).to_bytes(4, "little")
        path = self.bench.build(listing={"built": fabric.digest(fabric.seal(held))})
        path.write_bytes(held)
        with self.assertRaisesRegex(Refused, "not all further by 512 bytes"):
            open_built(path, original, self.bench.map)
