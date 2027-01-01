from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from bench.astray import is_astray
from bench.case import ENDLESS, Case, Outcome, Verdict
from bench.difference import difference_of, difference_so_far
from bench.machine import TOO_MANY_CALLS
from bench.moved import MOVED, is_moved
from bench.partly import endless_difference, undefined_difference
from bench.setting import MOST_INSTRUCTIONS

if TYPE_CHECKING:
    from bench.subject import Subject

UNALIGNED, UNSETTLED = "unaligned", "bounds that do not settle"
LOST = "the original loses a saved register or the stack"
NOWHERE = "pointer to nothing"
LONG_CASE = 4096
PATIENCE = 8

type Cells = list[tuple[int, int]]


class Comparison:
    def __init__(self, subject: Subject) -> None:
        self.subject = subject

    def of(self, case: Case) -> Verdict:
        case, original = self._played(case)
        self._note_early(case, original)
        cells = self.subject.cells()
        if original.fault == UNALIGNED:
            return Verdict(case, original, None, None, UNALIGNED, cells)
        if is_astray(case, original, self.subject, False):
            return Verdict(case, original, None, None, NOWHERE, cells)
        if original.is_cut:
            if original.fault == ENDLESS:
                return self._endless(case, original, cells)
            return self._undefined(case, original, cells)
        is_long = original.fault == TOO_MANY_CALLS
        if original.fault and not is_long:
            return Verdict(case, original, None, None, original.fault, cells)
        if not original.is_saved and not is_long:
            return Verdict(case, original, None, None, LOST, cells)
        ours = self.subject.play_ours(case)
        cells += self.subject.cells_of_ours(cells)
        if is_long and not self._leads_nowhere(case, original, ours):
            difference = difference_so_far(original, ours)
            return self._told(Verdict(case, original, ours, difference, None if difference else TOO_MANY_CALLS, cells))
        return self._whole(case, original, ours, cells)

    def _leads_nowhere(self, case: Case, original: Outcome, ours: Outcome) -> bool:
        return original.is_wild and ours.fault == UNALIGNED or is_astray(case, ours, self.subject, True)

    def _told(self, verdict: Verdict, times: int = 1) -> Verdict:
        if verdict.difference is None or not is_moved(self.subject, verdict.case, verdict.original, verdict.ours, times):
            return verdict
        return Verdict(verdict.case, verdict.original, None, None, MOVED, verdict.cells)

    def _whole(self, case: Case, original: Outcome, ours: Outcome, cells: Cells, times: int = 1) -> Verdict:
        if self._leads_nowhere(case, original, ours):
            return Verdict(case, original, None, None, NOWHERE, cells)
        return self._told(Verdict(case, original, ours, difference_of(original, ours, self.subject.layout), None, cells), times)

    def _played(self, case: Case) -> tuple[Case, Outcome]:
        subject = self.subject
        subject.allow(LONG_CASE if case.is_long else subject.most_calls)
        case, original = subject.settled(case)
        if original.fault == TOO_MANY_CALLS and subject.long_cases_left and not case.is_long:
            subject.long_cases_left -= 1
            subject.allow(LONG_CASE)
            case, original = subject.settled(replace(case, is_long=True))
            subject.is_bottomless = subject.is_bottomless or original.fault == TOO_MANY_CALLS
        if original.fault == ENDLESS and not original.is_cut and self._is_worth_it():
            original = subject.play(case, 1)
            subject.is_patient = subject.is_patient or not original.fault
        return case, original

    def _is_worth_it(self) -> bool:
        subject = self.subject
        subject.stopped += 1
        is_new = not subject.watch.now <= subject.coverage.seen | subject.glimpsed.seen
        return is_new and subject.endless_left > 0 or subject.stopped.bit_count() == 1

    def _note_early(self, case: Case, original: Outcome) -> None:
        subject = self.subject
        if subject.early is None or original.fault == UNSETTLED:
            return
        for register, address in subject.early.found.items():
            known = subject.early_reads.get(register)
            if known is None or len(case.memory) < len(known[1].memory):
                subject.early_reads[register] = address, case

    def _undefined(self, case: Case, original: Outcome, cells: Cells) -> Verdict:
        ours = self.subject.play_ours(case)
        if self._leads_nowhere(case, original, ours):
            return Verdict(case, original, None, None, NOWHERE, cells)
        difference = undefined_difference(original, ours)
        return self._told(Verdict(case, original, ours, difference, None if difference else original.fault, cells))

    def _endless(self, case: Case, original: Outcome, cells: Cells) -> Verdict:
        subject = self.subject
        subject.endless_left -= 1
        subject.alike_left -= 1
        reached = subject.reached()
        whole = subject.play(case, PATIENCE)
        self._note_early(case, whole)
        if not whole.fault:
            if not whole.is_saved or is_astray(case, whole, subject, False):
                return Verdict(case, whole, None, None, NOWHERE if whole.is_saved else LOST, cells)
            return self._whole(case, whole, subject.play_ours(case, PATIENCE * PATIENCE), cells, PATIENCE)
        ours = subject.play_ours(case, 1)
        reached = subject.reached_with_ours(reached)
        if self._leads_nowhere(case, original, ours):
            return Verdict(case, original, None, None, NOWHERE, cells)
        if ours.fault == ENDLESS:
            difference = endless_difference(original, ours, lambda is_ours, times: self._longer(case, is_ours, times))
        else:
            difference = f"ours: {ours.fault or 'it returns'} where the original never ends"
        subject.put_back(reached)
        return self._told(Verdict(case, original, ours, difference, None if difference else original.fault, cells))

    def _longer(self, case: Case, is_ours: bool, times: int) -> Outcome:
        subject = self.subject
        if not is_ours:
            return subject.play(case, times)
        subject.setting.most_instructions = times * MOST_INSTRUCTIONS
        try:
            return subject.play_ours(case, 1)
        finally:
            subject.setting.most_instructions = MOST_INSTRUCTIONS
