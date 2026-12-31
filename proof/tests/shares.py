from __future__ import annotations

import io
import sys
import unittest
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

PROOF = Path(__file__).resolve().parent.parent
AT_ONCE = 3
SHARES: tuple[tuple[str, ...], ...] = (
    (
        "test_doubts",
    ),
    (
        "test_machine",
        "test_answers",
    ),
    (
        "test_commands",
        "test_floating",
    ),
    (
        "test_holes",
        "test_followed",
        "test_together",
    ),
    (
        "test_added",
        "test_partly",
    ),
    (
        "test_excess",
        "test_source",
        "test_decode",
        "test_fine",
    ),
    (
        "test_early",
        "test_reading",
        "test_silence",
        "test_shares",
        "test_wides",
    ),
)


def each_test(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for each in suite:
        if isinstance(each, unittest.TestSuite):
            yield from each_test(each)
        else:
            yield each


def names_in_the_folder() -> list[str]:
    found = unittest.TestLoader().discover(str(PROOF / "tests"), top_level_dir=str(PROOF))
    return [each.id().removeprefix("tests.") for each in each_test(found)]


def is_in(name: str, share: tuple[str, ...]) -> bool:
    return any(name == each or name.startswith(f"{each}.") for each in share)


def refusal_of(line: str, result: unittest.TestResult) -> str | None:
    if not result.wasSuccessful():
        return f"{line} fails"
    if not result.testsRun or result.skipped:
        return f"{line}: {result.testsRun} tests run and {len(result.skipped)} skipped, each one is needed"
    return None


def run(line: str) -> tuple[str, str | None]:
    told = io.StringIO()
    suite = unittest.TestLoader().loadTestsFromName(f"tests.{line}")
    result = unittest.TextTestRunner(told, verbosity=2, durations=0).run(suite)
    return told.getvalue(), refusal_of(line, result)


def main(arguments: list[str]) -> int:
    known = [str(rank) for rank in range(1, len(SHARES) + 1)]
    if len(arguments) != 1 or arguments[0] not in known:
        print(f"usage: python3 -m tests.shares <{known[0]} to {known[-1]}>", file=sys.stderr)
        return 2
    refusals = []
    with ProcessPoolExecutor(AT_ONCE, max_tasks_per_child=1) as pool:
        for told, refusal in pool.map(run, SHARES[int(arguments[0]) - 1]):
            print(told, flush=True)
            refusals += [refusal] if refusal else []
    print("\n".join(refusals) or "each test of this share passes")
    return 1 if refusals else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
