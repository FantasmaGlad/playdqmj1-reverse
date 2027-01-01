from __future__ import annotations

import functools

from bench.case import Case
from bench.judge import SIMULATED, Judge
from bench.search import CASE_WORK, again
from bench.subject import Subject


class Healthy:
    def __init__(self, judge: Judge, name: str, mode: str = SIMULATED) -> None:
        self.judge, self.name, self.mode = judge, name, mode
        self.played = self.work = 0

    @functools.cached_property
    def subject(self) -> Subject:
        return self.judge.subject(self.name, self.mode)

    def differs(self, case: Case) -> bool:
        is_apart = again(self.subject, case) is not None
        self.played += 1
        self.work = self.subject.work + CASE_WORK * self.played
        return is_apart
