from __future__ import annotations

import unittest
from pathlib import Path

from batching.csource import Edit
from batching.faults import JUSTIFICATIONS, Fault
from batching.reasons import Reasons
from batching.tells import Tells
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
\ts16 variance;
\ts16 cost;
\tu16 tier : 3;
};
extern struct fighter fighters[8];
extern const struct skill *skills;
extern u8 gauge;
extern u16 tiers;
u8 skill_element(u32 skill);
u8 skill_aim(u32 skill);
s16 skill_variance(u32 skill);
s16 skill_power_min(u32 skill);
s16 cost_of_skill(int foe);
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
RANGE_ROWS = """result draw 0 3 : each of the four returns loads a constant
result level_bracket 0 3 : each of the four returns loads a constant
result skill_aim 0 3 : every record of the skill table was read, and a number past its end gives zero
result skill_element 0 27 : the element of every record of the skill table was read
"""


class Case(unittest.TestCase):
    def tree(self, ranges: str = RANGE_ROWS, justified: str = "") -> Tree:
        sample = Sample(self)
        sample.function("arm9", 0x02000000)
        files = {"include/game.h": HEADER, "battle/a.c": CODE}
        files |= {"rom/eur/ranges.txt": ranges, "rom/eur/justified.txt": justified}
        names = [("fighters", FIGHTERS), ("skills", SKILLS), ("gauge", GAUGE), ("tiers", TIERS)]
        return sample.plant_tree({"arm9": names}, files)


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


class Contradictions(Case):
    def test_a_type_that_a_field_or_a_sister_denies_is_told(self) -> None:
        tells = Tells(self.tree())
        for name, old, new, body, is_told in (
            ("skill_variance", "s16", "u8", "", True), ("skill_variance", "s16", "u16", "", True), ("skill_element", "u8", "s8", "", True),
            ("cost_of_skill", "s16", "u8", "", True), ("cost_of_skill", "u8", "s8", "", False), ("skill_power_min", "s16", "u8", "", True), ("level_bracket", "int", "s16", "", False),
            ("draw", "int", "s16", "return skills[0].variance;", False), ("draw", "int", "s8", "return skills[0].variance;", True),
            ("draw", "u16", "u8", "return (skills->tier);", False), ("draw", "s16", "u8", "return skill_power_min(1);", True),
            ("draw", "s16", "u8", "skill_power_min(1); return 0;", False),
        ):
            with self.subTest(name=name, new=new, body=body):
                self.assertEqual(tells.betray(name, Edit(Path("battle/a.c"), 0, old, new), body), is_told)
