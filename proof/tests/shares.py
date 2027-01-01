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
        "test_corpus.LoopThatHangsSimulated",
        "test_corpus.LoopSlowerThenAValueSimulated",
        "test_corpus.LoopFasterThenAValueSimulated",
        "test_corpus.LoopThatHangsStrict",
        "test_partly.Partly",
    ),
    (
        "test_machine",
        "test_partly.LongLoops.test_ours_ends_as_the_original",
        "test_corpus.LoopThatEndsSimulated",
        "test_corpus.LoopFasterThenAValueReal",
    ),
    (
        "test_corpus.LoopThatHangsReal",
        "test_doubts",
        "test_corpus.Corpus3",
        "test_kept.Products",
        "test_corpus.LoopFasterThenAValueStrict",
        "test_corpus.LoopSlowerThenAValueReal",
        "test_corpus.Named",
        "test_together",
    ),
    (
        "test_partly.LongLoops.test_ours_never_ends_and_callees_are_real",
        "test_holes",
        "test_commands",
        "test_followed",
        "test_corpus.LoopThatEndsStrict",
        "test_kept.Quotients",
        "test_answers",
    ),
    (
        "test_corpus.ManyFieldsSimulated",
        "test_corpus.Corpus2",
        "test_corpus.Corpus",
        "test_corpus.LoopSlowerThenAValueStrict",
        "test_corpus.LoopThenAValueStrict",
        "test_floating",
        "test_silence",
        "test_source",
        "test_decode",
        "test_verdicts",
        "test_systematic",
        "test_severed",
        "test_kept.Followed",
        "test_branches",
        "test_edges",
        "test_united",
        "test_formats",
        "test_unset",
        "test_renewed",
        "test_masked",
        "test_swept",
        "test_bounded",
        "test_astray",
        "test_whole",
        "test_planted",
        "test_picked",
        "test_repeated",
        "test_rows",
    ),
    (
        "test_corpus.Corpus1",
        "test_partly.LongLoops.test_ours_never_ends_and_callees_are_simulated",
        "test_partly.LongLoops.test_ours_never_ends_and_cells_change",
        "test_added",
        "test_corpus.ManyFieldsReal",
        "test_corpus.LoopThenAValueReal",
        "test_wides",
        "test_lasts",
        "test_corpus.Undefined",
    ),
    (
        "test_corpus.LoopThatEndsReal",
        "test_corpus.LoopThenAValueSimulated",
        "test_fine",
        "test_excess",
        "test_corpus.ManyFieldsStrict",
        "test_early",
        "test_reading",
        "test_parts",
        "test_shares",
        "test_owed",
        "test_cuts",
        "test_residue",
        "test_steps",
        "test_inventory",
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
