from __future__ import annotations

import unittest

from tests.needs import bench_only

try:
    from tests.sample import Sample
except ModuleNotFoundError:
    Sample = None

ORIGINAL = """.type f, %function
f:
    mov r1, #5
    and r2, r1, #255
    cmp r2, r0
    moveq r0, #1
    movne r0, #0
    bx lr"""
OURS = "int f(int a);\nint f(int a)\n{\n\treturn a == %d;\n}\n"


@bench_only
class Masked(unittest.TestCase):
    def test_a_mask_of_a_register_whose_value_is_known_is_followed(self) -> None:
        sample = Sample(self)
        sample.original(ORIGINAL, {"f": {"arguments": ["r0"]}})
        for value, verdict in ((5, "equal"), (4, "DIVERGES")):
            for mode in ("simulated", "strict", "real"):
                with self.subTest(value=value, mode=mode):
                    sample.ours(OURS % value)
                    report = sample.trial("f", mode, 600).report
                    self.assertEqual(report.verdict, verdict, report.reasons)


if __name__ == "__main__":
    unittest.main()
