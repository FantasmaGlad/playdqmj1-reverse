from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

from harness.core.driver import Driver
from harness.report import Difference, Divergence, Outcome, compare
from harness.roster.monsters import Member

TEAM_SIZE = 3
ACCEPTED = "ok"


class TeamCase(NamedTuple):
    id: str
    verdict: str
    member: Member

    def line(self) -> str:
        member = self.member
        return " ".join((
            self.verdict, str(member.species), str(member.level), str(member.synthesis),
            ",".join(f"{group}:{points}" for group, points in member.groups), str(member.weapon),
            f"{member.trait_bits:x}", ",".join(map(str, member.stats)),
            "".join(f"{tier:x}" for tier in member.resistances),
            ",".join(map(str, member.skills)) or "-",
        ))


def _listed(values: Iterable[int]) -> str:
    return ",".join(map(str, values))


def _derived(member: Member) -> str:
    return f"{_listed(member.resistances)}/{_listed(member.skills)}"


def _team(case: TeamCase, companions: list[Member], index: int) -> list[Member]:
    if case.verdict == ACCEPTED:
        return [case.member] * TEAM_SIZE
    team = [companions[(index + offset) % len(companions)] for offset in range(TEAM_SIZE)]
    team[index % TEAM_SIZE] = case.member
    return team


def _expected(case: TeamCase, team: list[Member], index: int) -> str:
    if case.verdict != ACCEPTED:
        return f"refused={index % TEAM_SIZE}:{case.verdict}"
    return f"accepted={' '.join(map(_derived, team))}"


def try_cases(driver: Driver, cases: list[TeamCase], companions: list[Member]) -> Outcome:
    outcome = Outcome()
    teams = [_team(case, companions, index) for index, case in enumerate(cases)]
    replies = driver.ask_all(
        f"judge {';'.join(member.request() for member in team)}" for team in teams
    )
    for index, (case, team, reply) in enumerate(zip(cases, teams, replies, strict=True)):
        expected = _expected(case, team, index)
        outcome.counts["accepted" if case.verdict == ACCEPTED else "refused"] += 1
        if reply != expected:
            shown = Difference(f"verdict on {case.line()}", expected, reply)
            outcome.divergences.append(Divergence(case.id, "judge", (shown,)))
    return outcome


def range_differences(
    driver: Driver, member: Member, low: tuple[int, ...], high: tuple[int, ...]
) -> tuple[Difference, ...]:
    reply = driver.fields(_range_request(member))
    return compare({"low": _listed(low), "high": _listed(high)}, reply)


def announced_low(driver: Driver, member: Member) -> tuple[int, ...]:
    return tuple(map(int, driver.fields(_range_request(member))["low"].split(",")))


def _range_request(member: Member) -> str:
    groups = " ".join(f"{group} {points}" for group, points in member.groups)
    return f"range {member.species} {member.level} {member.synthesis} {groups} {member.weapon}"
