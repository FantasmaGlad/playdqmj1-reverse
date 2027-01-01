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
        "test_partly.Partly",
        "test_corpus.ManyFieldsSimulated",
        "test_machine",
        "test_pointed.Pointed.test_a_rank_without_a_bound_leaves_the_functions_unknown",
        "test_corpus.LoopSlowerThenAValueReal",
        "test_inventory.Judged.test_each_cut_that_a_conversion_hides_is_named",
        "test_planted",
        "test_astray",
        "test_inventory.Judged.test_a_search_together_that_dies_is_told",
        "test_corpus.Undefined",
        "test_wides",
        "test_branches",
        "test_decode",
    ),
    (
        "test_systematic.Survivors.test_a_cut_held_in_a_structure_is_never_proved",
        "test_corpus.LoopThatEndsReal",
        "test_pointed.Pointed.test_a_table_that_the_game_writes_has_no_known_function",
        "test_inventory.Judged.test_each_cut_that_a_structure_hides_is_named",
        "test_partly.LongLoops.test_ours_never_ends_and_callees_are_simulated",
        "test_pointed.Pointed.test_a_call_of_the_same_function_by_a_pointer_of_the_memory",
        "test_inventory.Judged.test_a_cut_that_a_case_may_show_is_named_as_well",
        "test_cuts.Named.test_what_the_healthy_c_does_too_refuses_no_width",
        "test_cuts.Named.test_a_load_that_cuts_is_a_cut",
        "test_united",
        "test_unplanted",
        "test_narrowed",
    ),
    (
        "test_partly.LongLoops.test_ours_ends_as_the_original",
        "test_corpus.LoopThatHangsSimulated",
        "test_fine",
        "test_corpus.LoopFasterThenAValueSimulated",
        "test_corpus.LoopThenAValueReal",
        "test_added",
        "test_cuts.Named.test_a_pointer_to_the_low_half_is_a_cut",
        "test_cuts.Named.test_another_function_that_shares_the_helper_stops_no_width",
        "test_swept",
        "test_corpus.Unswept",
        "test_silent",
        "test_edges",
    ),
    (
        "test_corpus.Corpus1",
        "test_doubts",
        "test_judgements",
        "test_corpus.LoopSlowerThenAValueSimulated",
        "test_kept.Products",
        "test_early",
        "test_corpus.LoopThenAValueStrict",
        "test_corpus.ManyFieldsStrict",
        "test_cuts.Named.test_a_remainder_is_a_cut",
        "test_together",
        "test_systematic.Survivors.test_a_cut_in_a_structure_that_a_helper_fills_is_never_proved",
        "test_pointed.Pointed.test_a_function_that_only_returns_reads_nothing",
        "test_pointed.Pointed.test_a_register_that_a_condition_may_write_is_still_read",
        "test_parts",
        "test_bounded",
    ),
    (
        "test_resumed",
        "test_systematic.Survivors.test_a_cut_in_an_array_of_the_stack_is_never_proved",
        "test_corpus.LoopThatHangsStrict",
        "test_holes",
        "test_corpus.LoopSlowerThenAValueStrict",
        "test_pointed.Pointed.test_a_constant_table_read_after_a_call_never_changes",
        "test_corpus.Named",
        "test_answers",
        "test_rows",
        "test_floating",
        "test_reading",
        "test_masked",
    ),
    (
        "test_corpus.Corpus",
        "test_corpus.LoopThatEndsSimulated",
        "test_corpus.LoopThenAValueSimulated",
        "test_cuts.Named.test_a_width_refused_for_its_sign_is_no_proof",
        "test_followed",
        "test_corpus.LoopThatEndsStrict",
        "test_corpus.ManyFieldsReal",
        "test_moved",
        "test_cuts.Named.test_an_array_given_to_a_helper_through_a_pointer_that_is_not_followed_is_named",
        "test_severed",
        "test_pointed.Pointed.test_a_pointer_is_never_aimed_at_the_function_that_calls_it",
    ),
    (
        "test_corpus.Corpus3",
        "test_corpus.Corpus2",
        "test_renewed",
        "test_lasts",
        "test_partly.LongLoops.test_ours_never_ends_and_cells_change",
        "test_corpus.LoopFasterThenAValueStrict",
        "test_formats",
        "test_cuts.Named.test_a_mask_in_a_macro_is_a_cut",
        "test_kept.Quotients",
        "test_cuts.Named.test_two_shifts_are_a_cut",
        "test_ours",
        "test_pointed.Pointed.test_a_jump_alone_hands_its_registers_on",
        "test_pointed.Pointed.test_each_rank_under_a_mask_is_known",
        "test_pointed.Pointed.test_only_a_call_known_in_part_may_be_given_more",
        "test_inventory.Written",
        "test_cuts.Restorations",
        "test_source",
        "test_verdicts",
        "test_cuts.Together",
        "test_inventory.Seen",
        "test_systematic.Places",
    ),
    (
        "test_corpus.LoopThatHangsReal",
        "test_commands",
        "test_pointed.Pointed.test_an_argument_that_one_function_of_the_table_may_read",
        "test_whole",
        "test_unset",
        "test_pointed.Pointed.test_an_argument_that_no_function_of_a_constant_table_reads",
        "test_excess",
        "test_silence",
        "test_systematic.Survivors.test_a_width_that_is_not_planted_forbids_equal",
        "test_stacked",
        "test_kept.Followed",
    ),
    (
        "test_owed.Told.test_the_line_of_a_survivor_of_a_form_is_not_idle",
        "test_partly.LongLoops.test_ours_never_ends_and_callees_are_real",
        "test_owed.Told.test_a_fault_of_a_form_whose_process_dies_is_told",
        "test_inventory.Judged.test_each_cut_that_is_written_otherwise_is_named",
        "test_inventory.Judged.test_each_cut_that_a_view_or_a_condition_hides_is_named",
        "test_picked",
        "test_corpus.LoopFasterThenAValueReal",
        "test_cuts.Named.test_what_is_taken_away_is_a_cut",
        "test_steps",
        "test_cuts.Named.test_the_size_that_a_structure_must_have_stops_no_width",
        "test_systematic.Survivors.test_a_cut_before_two_neighbours_leaves_no_survivor",
        "test_owed.Owed",
        "test_residue",
        "test_shares",
        "test_inventory.Inventory",
        "test_inventory.Views",
        "test_systematic.Widths",
        "test_systematic.Chosen",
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
