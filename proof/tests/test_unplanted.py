from __future__ import annotations

import unittest

from tests import test_commands
from tests.needs import bench_only

READS = "extern int variable[2];\n%sint lonely(int v);\nint lonely(int v)\n{\n\treturn %s;\n}\n"
FORGOTTEN = {
    "sign": ("", "-variable[v]"), "bits": ("", "~variable[v]"), "address": ("", "(int)&variable[v]"), "macro": ("#define LAST 0x7f\n", "LAST"),
    "macro of a place": ("#define FIRST variable[0]\n", "FIRST"), "enumeration": ("enum place { NONE, LAST };\n", "variable[LAST]"),
    "call": ("int clamp(int v);\n", "clamp(v)"),
}


@bench_only
class Unplanted(unittest.TestCase):
    setUp, run_main, planted = test_commands.Commands.setUp, test_commands.Commands.run_main, test_commands.Commands.planted

    def test_a_function_that_only_reads_a_place_has_nothing_to_plant(self) -> None:
        held = "struct held { u8 state; };\nextern const struct held *aimed;\n"
        self.sample.write("rom/eur/arm9.sym", (self.sample.tree / "rom/eur/arm9.sym").read_text() + "aimed 0x02100010\n")
        for before, given in (("", "variable[v]"), (held, "aimed->state")):
            text = READS % (before, given)
            self.sample.ours(text.replace("(int v)", "(void)") if before else text)
            report = self.planted("lonely")
            with self.subTest(given=given):
                self.assertEqual((report["verdict"], report["planted"], report["sites"], report["reasons"]), ("equal", 0, 0, []))
                self.assertRegex(report["note"], r"^no place for a fault, in \d+ instructions, and its body only reads a place$")

    def test_a_forgotten_place_is_never_nothing(self) -> None:
        for name, given in FORGOTTEN.items():
            text = READS % given
            self.sample.ours(text if "v" in given[1].replace("variable", "") else text.replace("(int v)", "(void)"))
            report = self.planted("lonely")
            with self.subTest(name=name):
                self.assertTrue(report["verdict"] == "SHORT" or report["planted"], report)
                self.assertNotIn("note", report)

    def test_the_place_that_no_form_reads_is_named(self) -> None:
        self.sample.ours(READS % FORGOTTEN["bits"])
        self.assertEqual(self.planted("lonely")["reasons"][1], "no form of fault reads ~ in game/ours.c:6")


if __name__ == "__main__":
    unittest.main()
