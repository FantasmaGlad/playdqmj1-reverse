from __future__ import annotations

import unittest
from pathlib import Path

from batching.csource import Edit
from batching.faults import DOMAINS, JUSTIFICATIONS, Fault
from batching.reasons import Reasons
from batching.records import Records
from batching.tree import Tree
from tests.sample import Sample

FIGHTERS, SKILLS, GAUGE, TIERS = 0x02100000, 0x02101000, 0x02102000, 0x02103000
HEADER = """#include "types.h"
struct fighter {
\tu8 weapon;
\tu8 attack_stage;
\tu8 resistances[2];
\tu8 tension : 3;
\tu8 stunned : 1;
\tu8 unknown_5;
\tu16 hp;
};
struct skill {
\tu8 element;
\tu8 aim;
};
SIZE_IS(struct fighter, 8);
FIELD_AT(struct fighter, weapon, 0x0);
FIELD_AT(struct fighter, attack_stage, 0x1);
FIELD_AT(struct fighter, resistances, 0x2);
FIELD_AT(struct fighter, unknown_5, 0x5);
FIELD_AT(struct fighter, hp, 0x6);
SIZE_IS(struct skill, 2);
FIELD_AT(struct skill, element, 0x0);
extern struct fighter fighters[8];
extern const struct skill *skills;
extern u8 gauge;
extern u16 tiers;
u8 skill_element(u32 skill);
u8 skill_aim(u32 skill);
s16 skill_variance(u32 skill);
s16 skill_power_min(u32 skill);
s16 power_of_skill(int target);
int level_bracket(int level);
int draw(void);
"""
CODE = """#include "game.h"
int draw(void)
{
\tu8 tier = fighters[0].resistances[0];
\treturn tier;
}
s16 power_of_skill(int target)
{
\treturn target;
}
"""
DOMAIN_ROWS = """* @skills 2 256 0 1 27 : the element of every record of the skill table was read
* fighters 8 8 2 2 7 : a resistance tier is one of eight
* fighters 8 8 4 1 4 7 : the only writers of the tension stop at four
"""
RANGE_ROWS = """result draw 0 3 : each of the four returns loads a constant
result level_bracket 0 3 : each of the four returns loads a constant
result skill_aim 0 3 : every record of the skill table was read, and a number past its end gives zero
result skill_element 0 27 : the element of every record of the skill table was read
"""


class Case(unittest.TestCase):
    def tree(self, domains: str = DOMAIN_ROWS, ranges: str = RANGE_ROWS, justified: str = "") -> Tree:
        sample = Sample(self)
        sample.function("arm9", 0x02000000)
        files = {"include/game.h": HEADER, "battle/a.c": CODE, "rom/eur/domains.txt": domains}
        files |= {"rom/eur/ranges.txt": ranges, "rom/eur/justified.txt": justified}
        names = [("fighters", FIGHTERS), ("skills", SKILLS), ("gauge", GAUGE), ("tiers", TIERS)]
        return sample.plant_tree({"arm9": names}, files)


class Bounds(Case):
    def said(self, key: str, **lists: str) -> str | None:
        fault = Fault("bound", "power_of_skill", "", (), ((DOMAINS, key),))
        return Reasons(self.tree(**lists), 1).reason(fault)

    def test_a_reason_names_the_field_that_is_bounded(self) -> None:
        self.assertEqual(self.said("* fighters 8 8 0 1 134"), "the only writers of the weapon stop at 134")
        self.assertEqual(self.said("* fighters 8 8 1 1 1"), "the only writers of the attack stage stop at one")
        self.assertEqual(self.said("* gauge 1 1 0 1 3"), "the only writers of the gauge stop at three")

    def test_a_field_without_a_name_or_already_bounded_has_no_reason(self) -> None:
        for key in ("* fighters 8 8 5 1 3", "* fighters 8 8 4 1 3", "* fighters 8 8 3 1 5"):
            with self.subTest(key):
                self.assertIsNone(self.said(key))
        for base in ("fighters", f"{FIGHTERS:#010x}"):
            with self.subTest(base):
                self.assertIsNone(self.said("* fighters 8 8 0 1 3", domains=f"{DOMAIN_ROWS}* {base} 8 8 0 1 9 : a count stops at nine\n"))

    def test_a_reason_that_speaks_of_something_else_is_not_taken(self) -> None:
        self.assertIsNone(self.said("* fighters 8 8 0 1 134", domains="* fighters 8 8 2 2 7 : a resistance tier is one of eight\n"))
        self.assertIsNone(self.said("* fighters 8 8 0 1 134", domains="* gauge 1 1 0 1 7 : a battle holds eight fighters\n"))


class Results(Case):
    def said(self, function: str, new: str = "u8", **lists: str) -> set[str | None]:
        fault = Fault("justified", function, "", (Edit(Path("battle/a.c"), 0, "", new),), ((JUSTIFICATIONS, f"result {function}"),))
        tree = self.tree(**lists)
        return {Reasons(tree, seed).reason(fault) for seed in range(12)}

    def test_a_reason_speaks_of_the_same_function(self) -> None:
        whole = "every record of the skill table was read, and a number past its end gives zero"
        self.assertEqual(self.said("skill_variance"), {whole, "the variance of every record of the skill table was read"})
        self.assertEqual(self.said("skill_power_min"), {whole})

    def test_a_function_that_no_reason_fits_has_none(self) -> None:
        for name in ("power_of_skill", "draw", "level_bracket", "nobody"):
            with self.subTest(name):
                self.assertEqual(self.said(name), {None})

    def test_a_width_follows_the_type_that_is_planted(self) -> None:
        row = "result skill_aim : a skill only holds a byte\n"
        self.assertEqual(self.said("skill_variance", "u16", ranges="", justified=row), {"a skill only holds a half-word"})
        self.assertEqual(self.said("skill_variance", "u16", ranges="", justified="result skill_aim : a skill at 0x02000000\n"), {None})


class Fields(Case):
    def test_a_field_is_read_from_the_headers(self) -> None:
        records = Records(self.tree())
        found = records.field("fighters", 1, [8], 64)
        self.assertEqual(found.row(3) if found else None, "* fighters 8 8 1 1 3")
        found = records.field("fighters", 0, [], 64)
        self.assertEqual(found.row(134) if found else None, "* fighters 8 1 0 1 134")
        found = records.field("gauge", 0, [], None)
        self.assertEqual(found.row(3) if found else None, "* gauge 1 1 0 1 3")
        for symbol, offset, steps, room in (
            ("fighters", 0, [4], 64), ("fighters", 0, [8], 7), ("fighters", 4, [8], 64), ("fighters", 5, [8], 64), ("fighters", 6, [8], 64),
            ("tiers", 0, [], 2), ("gauge", 1, [], 2), ("none", 0, [], 2),
        ):
            with self.subTest(symbol=symbol, offset=offset, steps=steps):
                self.assertIsNone(records.field(symbol, offset, steps, room))
