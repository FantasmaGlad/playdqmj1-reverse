from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

HEAD = "struct s { u32 rank; u32 by; };\nint picks(const struct s *p);\n"
TABLE = "\tstatic const u32 masks[4] = { 8, 16, 32, 64 };\n\n"
BODY = "int picks(const struct s *p)\n{\n%s\tif (p->rank >= 4 || p->by >= 32)\n\t\treturn 0;\n\treturn %s >> p->by & 1;\n}\n"
RIGHT = HEAD + BODY % ("", "(8u << p->rank)")
FEW = 400


@bench_only
class Swept(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)
        self.sample.compiled(RIGHT, {"picks": {"arguments": ["r0"]}})

    def verdict(self, table: str, mode: str) -> str:
        self.sample.ours(HEAD + BODY % (table, "masks[p->rank]"))
        return self.sample.verdict("picks", mode, FEW)

    def test_each_bit_of_each_entry_is_compared(self) -> None:
        for rank, entry in enumerate(("8", "16", "32", "64")):
            for bit in (1, 17, 30):
                for mode in ("simulated", "real"):
                    with self.subTest(rank=rank, bit=bit, mode=mode):
                        wrong = TABLE.replace(f" {entry}", f" {entry} | 1 << {bit}")
                        self.assertEqual(self.verdict(wrong, mode), "DIVERGES")

    def test_the_right_table_is_equal(self) -> None:
        for mode in ("simulated", "strict", "real"):
            with self.subTest(mode=mode):
                self.assertEqual(self.verdict(TABLE, mode), "equal")


if __name__ == "__main__":
    unittest.main()
