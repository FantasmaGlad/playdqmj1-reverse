import unittest
from unittest import mock

from harness.battle import scenes
from harness.battle.model import Battle, Mode, Order, complete
from harness.battle.scenes import parse, playable_tables, unknown_records
from harness.core.driver import DriverFault
from harness.report import Difference, Divergence

TIERS = " ".join(["1"] * 28)
TEXT = f"""table DamageTbl.bin 0700000003000000fa00000000000000
table DamageItemTbl.bin 0900000000000000
table ItemTbl.bin 00000000000000005555
scene 2 7 99 duel
fighter 0 20 400 200 200 100 100 200 5 0 0 {TIERS} 1 9
fighter 1 20 300 200 200 100 100 200 5 0 0 {TIERS}
item 0 4 2
turn 0 4 skill 1 4 0 skill 0 3 0 item 4
"""


class SceneTest(unittest.TestCase):
    def test_a_scene_is_read_with_its_teams_items_and_turns(self):
        scene = parse(TEXT).scenes[0]
        self.assertEqual((scene.name, scene.mode, scene.seed), ("duel", Mode.ARENA, (7, 99)))
        battle = scene.battle()
        self.assertEqual(battle.fighters()[0].skills, (1, 9))
        self.assertEqual(battle.fighters()[4].hp, 300)
        self.assertEqual(battle.items, ({4: 2}, {}))
        self.assertEqual(scene.turns, [(Order(0, 4, 1), Order(4, 0, 0), Order(3, 0, 4, "item"))])

    def test_an_unknown_entry_is_refused(self):
        with self.assertRaisesRegex(DriverFault, "unknown scene entry dance"):
            parse("dance 1")

    def test_the_tables_take_the_routines_and_the_weapons_of_the_rom(self):
        rom = {
            "DamageTbl.bin": bytes.fromhex("07aabbcc0900000007ddddddff000000"),
            "DamageItemTbl.bin": bytes.fromhex("0911121300000000"),
            "ItemTbl.bin": bytes.fromhex("0102030405060708ffff9999"),
        }
        tables = playable_tables(parse(TEXT), rom)
        self.assertEqual(tables["DamageTbl.bin"].hex(), "07aabbcc03000000fa00000000000000")
        self.assertEqual(tables["DamageItemTbl.bin"].hex(), "0911121300000000")
        self.assertEqual(tables["ItemTbl.bin"].hex(), "010203040506070855559999")

    def test_a_record_without_its_scene_is_a_divergence(self):
        found = unknown_records(parse(TEXT), "[duel]\nline\n[lost]\nline\n")
        self.assertEqual([one.case for one in found], ["lost"])


class RecordTest(unittest.TestCase):
    def played(self, recorded, differences=(), departed=()):
        match = mock.MagicMock(seen={"solo": "1:0", "synced": "0:0"})
        match.departed.return_value = list(departed)
        match.play.return_value = differences
        with mock.patch.object(scenes.observed, "describe", return_value="line"):
            scene = parse(TEXT).scenes[0]
            outcome = scenes.play_scene(match, scene, recorded, lambda _: None)
        return [(one.case, one.place) for one in outcome.divergences]

    def test_a_scene_equal_to_its_record_conforms(self):
        self.assertEqual(self.played(["line"]), [])

    def test_a_turn_that_differs_is_a_divergence(self):
        wrong = (Difference("4.hp", "1", "2"),)
        self.assertEqual(self.played(["line"], wrong), [("duel", "turn 1")])

    def test_a_turn_that_departs_from_the_game_hides_no_divergence(self):
        departed = Divergence("duel", "turn 1", (), "lowest_wit_only")
        wrong = Difference("4.hp", "1", "2")
        self.assertEqual(self.played(["line"], (), (departed,)), [("duel", "turn 1")])
        self.assertEqual(self.played(["line"], (wrong,), (departed,)), [("duel", "turn 1")] * 2)

    def test_a_stale_longer_or_absent_record_is_a_divergence(self):
        for recorded in (["old"], ["line", "line"], None):
            self.assertEqual(self.played(recorded), [("duel", "observed.txt of the core")])


class OrderTest(unittest.TestCase):
    def test_every_standing_fighter_gets_an_order(self):
        given = Order(4, 0, 1)
        orders = complete((given,), (0, 4))
        self.assertEqual({order.actor for order in orders}, {0, 4})
        self.assertIn(given, orders)

    def test_a_battle_seeds_the_generator_of_its_mode(self):
        battle = Battle(((), ()), Mode.SOLO, (5, 6))
        self.assertEqual(battle.request(), "battle 0 5 6 0 0")
        battle = Battle(((), ()), Mode.WIFI_SYNCED, (5, 6))
        self.assertEqual(battle.request(), "battle 128 0 0 5 6")
