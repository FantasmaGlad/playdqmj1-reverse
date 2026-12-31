import json
import random
from dataclasses import replace

from player import stream
from player.built import Built
from player.errors import Refused
from player.exclusion import STREAM, load_exclusions
from player.rules import Rules
from player.scene import EXCLUSIONS, Start
from player.session import Checkpoint
from player.stream import BLOCK, load_stream
from tests import fabric
from tests.test_rules import LOADED, STACKS, MemoryBench, words

FILE, ENTRY, DATA, PART = 0x200, 0x4000, 0x68, 0x3000
RINGS, NODES, BLOCKS = 0x020A1880, 0x02088AD0, 4
RING = BLOCKS * BLOCK
START, SHIFT = 0x1400, 0x200


class StreamTest(MemoryBench):
    def setUp(self):
        super().setUp()
        self.one = load_exclusions(EXCLUSIONS)["music-stream"]
        self.player, self.layout = self.one.span.address, load_stream()
        self.rom = random.Random(1).randbytes(0x10000)
        path = self.bench.directory / "music.nds"
        path.write_bytes(self.rom)
        self.original = replace(self.original, path=path)

    def put(self, main, address, data):
        main[address - fabric.MAIN:address - fabric.MAIN + len(data)] = data

    def commands(self, main, turns):
        nodes = [NODES + 0x30 * ((k + turns) % 8) for k in range(8)]
        for before, node, after in zip([0, *nodes], nodes, [*nodes[1:], 0]):
            self.put(main, node, words(before, after))
        self.put(main, self.layout.commands, words(nodes[0], nodes[-1]))
        return nodes[-1]

    def machine(self, played, rom=None, file=FILE, ticks=7):
        rom, main, blocks = rom or self.rom, bytearray(self.memory["main"]), played // BLOCK
        fields = {
            0x28: RING, 0x2C: BLOCKS, 0x38: blocks % BLOCKS, 0x80: file, 0xA4: ENTRY,
            0xA8: 0x4D525453, 0xC0: 0x020000, 0xD0: DATA, 0xD4: 1, 0xD8: PART,
            0x12C: RINGS, 0x160: played,
        }
        start = file + ENTRY + DATA
        for track in (0, 1):
            for block in range(blocks - BLOCKS, blocks):
                at = start + track * PART + block * BLOCK
                place = RINGS + track * RING + block % BLOCKS * BLOCK
                self.put(main, place, rom[at:at + BLOCK])
        end, target = start + PART + played, RINGS + RING + (blocks - 1) % BLOCKS * BLOCK
        fields |= {0x88: end, 0x8C: target}
        for offset, value in fields.items():
            self.put(main, self.player + offset, words(value))
        held = {
            "position": end, "position-before": end - BLOCK, "target": target,
            "target-end": target + BLOCK, "first-target": target - RING, "played": played,
            "played-before": played - BLOCK, "place-in-entry": played - BLOCK + DATA,
            "command": self.commands(main, blocks),
        }
        for address, name in self.layout.words:
            self.put(main, address, words(held[name]))
        page = end // BLOCK * BLOCK
        self.put(main, self.layout.page, words(page))
        self.put(main, self.layout.page_bytes, rom[page:page + BLOCK])
        self.put(main, self.layout.ticks, words(ticks))
        return main

    def rules(self, exclusions=None, path=None, kind="state"):
        chosen = (self.one,) if exclusions is None else exclusions
        scene = replace(self.scene, exclusions=chosen, start=Start(kind, None))
        cartridge = replace(self.original, path=path or self.original.path)
        return Rules(self.original, scene, Built(cartridge, (), ()))

    def found(self, mine, other, rules=None, index=0):
        left, right = (
            Checkpoint(index, 1, LOADED, b"", self.memory | {"main": bytes(main)}, "rest", 0,
                       *STACKS)
            for main in (mine, other)
        )
        findings = (rules or self.rules()).memory(left, right)
        return sum(one.count for one in findings)

    def differing(self, mine, other):
        return sum(x != y for x, y in zip(mine, other))

    def refused(self, mine, other):
        self.assertEqual(self.found(mine, other), self.differing(mine, other))
        self.assertGreater(self.differing(mine, other), 0)

    def test_one_block_apart_is_judged_against_the_cartridge(self):
        for mine, other in ((START, START - BLOCK), (START - BLOCK, START)):
            pair, rules = [self.machine(mine), self.machine(other)], self.rules()
            self.assertGreater(self.differing(*pair), 1000)
            self.assertEqual(self.found(*pair, rules), 0)
            used = rules.used["music-stream"]
            self.assertEqual((used.checkpoints, used.most_bytes), (1, self.differing(*pair)))

    def test_a_scene_that_does_not_name_the_music_compares_it(self):
        pair = self.machine(START), self.machine(START - BLOCK)
        self.assertEqual(self.found(*pair, self.rules(())), self.differing(*pair))

    def test_a_false_byte_is_seen_apart_or_together(self):
        for place in (RINGS, RINGS + RING - 1, RINGS + RING, RINGS + 2 * RING - 1,
                      self.layout.page_bytes, self.layout.page_bytes + BLOCK - 1):
            for played in (START, START - BLOCK):
                faulty = self.machine(played)
                faulty[place - fabric.MAIN] ^= 1
                self.refused(self.machine(START), faulty)
                self.refused(faulty, self.machine(START if played != START else START - BLOCK))

    def test_two_blocks_apart_are_seen(self):
        for away in (2, 3, 4):
            self.refused(self.machine(START), self.machine(START - away * BLOCK))
            self.refused(self.machine(START - away * BLOCK), self.machine(START))

    def test_the_two_sides_exchanged_are_seen(self):
        faulty = self.machine(START - BLOCK)
        at = RINGS - fabric.MAIN
        faulty[at:at + 2 * RING] = faulty[at + RING:at + 2 * RING] + faulty[at:at + RING]
        self.refused(self.machine(START), faulty)

    def test_a_music_that_stays_behind_is_seen_at_the_next_checkpoint(self):
        rules = self.rules()
        for index, together in enumerate((False, True, False, False, False)):
            played = START + index * BLOCK
            pair = self.machine(played), self.machine(played if together else played - BLOCK)
            expected = self.differing(*pair) if index in (3, 4) else 0
            self.assertEqual(self.found(*pair, rules, index), expected, index)
        still = self.machine(START)
        rules = self.rules()
        self.assertEqual(self.found(self.machine(START + BLOCK), still, rules), 0)
        self.assertGreater(self.found(self.machine(START + 3 * BLOCK), still, rules, 1), 0)

    def test_every_word_that_follows_the_block_is_judged(self):
        places = [address for address, _ in self.layout.words]
        places += [self.layout.page, self.layout.commands, self.layout.commands + 4]
        places += [self.player + at for at in (0x38, 0x88, 0x8C)]
        places += [NODES + 0x30 * k + at for k in range(8) for at in (0, 4)]
        for place in places:
            faulty = self.machine(START - BLOCK)
            faulty[place - fabric.MAIN] ^= 4
            self.refused(self.machine(START), faulty)

    def test_what_is_beside_the_music_stays_compared(self):
        places = [self.player - 1, self.player + stream.PLAYER_SIZE, self.player + 0x34]
        places += [RINGS - 1, RINGS + 2 * RING, self.layout.page + 4, self.layout.ticks + 4]
        places += [NODES + 8, self.layout.commands + 8]
        for place in places:
            faulty = self.machine(START - BLOCK)
            faulty[place - fabric.MAIN] ^= 1
            self.assertEqual(self.found(self.machine(START), faulty), 1, hex(place))

    def test_the_clock_turns_once_with_the_later_rest(self):
        for mine, other, seen in (((START, 8), (START - BLOCK, 7), 0),
                                  ((START - BLOCK, 7), (START, 8), 0),
                                  ((START, 7), (START - BLOCK, 8), 1),
                                  ((START, 9), (START - BLOCK, 7), 1),
                                  ((START, 8), (START, 7), 1)):
            pair = [self.machine(played, ticks=ticks) for played, ticks in (mine, other)]
            self.assertEqual(self.found(*pair), seen, (mine, other))

    def test_a_built_rom_played_whole_is_read_at_its_own_place(self):
        path, longer = self.bench.directory / "longer.nds", bytes(SHIFT) + self.rom
        path.write_bytes(longer)
        mine = self.machine(START)
        other = self.machine(START - BLOCK, longer, FILE + SHIFT)
        for kind, seen in (("boot", 1), ("state", self.differing(mine, other))):
            self.assertEqual(self.found(mine, other, self.rules(path=path, kind=kind)), seen)

    def test_a_music_of_another_shape_is_compared(self):
        for offset, value in ((0xA8, 0), (0xC0, 0x020001), (0xC0, 0x010000), (0xD4, 2),
                              (0x2C, 0), (0x28, RING * 2), (0x12C, 0x023FFFFC), (0xD8, 0x1000)):
            pair = self.machine(START), self.machine(START - BLOCK)
            for main in pair:
                self.put(main, self.player + offset, words(value))
            self.refused(*pair)

    def test_a_faulty_description_is_refused(self):
        document = json.loads(stream.STREAM.read_text())
        first = document["words"][0]
        for changes, reason in (
            ({"schema": 2}, "schema: expected an integer"), ({"words": []}, "a list of 1 to"),
            ({"words": [first, first]}, "an entry is repeated"),
            ({"words": [first | {"holds": "rest"}]}, "expected one of position"),
            ({"words": [first | {"address": "0x0207a81d"}]}, "a whole word"),
            ({"ticks": first}, "holds is unknown"),
            ({"page": document["page"] | {"bytes": "0x023fff00"}}, "out of the main memory"),
            ({"page": document["page"] | {"proof": " "}}, "expected a text"),
        ):
            path = self.bench.store(document | changes, "stream")
            with self.assertRaisesRegex(Refused, reason):
                load_stream(path)

    def test_a_cartridge_that_cannot_be_read_is_refused(self):
        rules = self.rules(path=self.bench.directory / "absent.nds", kind="boot")
        with self.assertRaisesRegex(Refused, "absent.nds: cannot be read"):
            self.found(self.machine(START), self.machine(START - BLOCK), rules)

    def test_the_music_has_the_rule_and_the_size_of_its_player(self):
        self.assertEqual((self.one.rule, self.one.span.size), (STREAM, stream.PLAYER_SIZE))
