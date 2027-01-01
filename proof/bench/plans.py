from __future__ import annotations

import json
import math
from dataclasses import astuple, dataclass
from typing import Any

from bench.judge import LEAST_REAL, PLANS, REAL, Plan
from bench.search import Budget
from bench.session import Session

FAULTS_JUDGED, FAULTS_SEED = 10, 1
PLACES_PER_FAULT, MOST_FAULTS = 10, 60


@dataclass(frozen=True)
class Effort:
    simulated: Budget
    strict: int
    real: Budget


STEP = Effort(Budget(2_000, work=625_000), 500_000, Budget(200, work=1_000_000))
WHOLE = Effort(Budget(20_000, work=7_500_000), 0, Budget(1_000, work=4_000_000))


def faults_wanted(places: int) -> int:
    return min(max(FAULTS_JUDGED, math.ceil(places / PLACES_PER_FAULT)), MOST_FAULTS)


def plan_for(session: Session, mode: str) -> Plan:
    choice, plan = session.choice, PLANS[mode]
    least = plan.least if mode == REAL else max(choice.cases or plan.budget.cases, LEAST_REAL)
    work, enough = 0 if choice.seconds else plan.budget.work, plan.least if mode == REAL else 0
    budget = Budget(choice.cases or plan.budget.cases, choice.seconds or plan.budget.seconds, work, plan.budget.most, enough)
    seeds = tuple(range(choice.seed, choice.seed + len(plan.seeds))) if choice.seed else plan.seeds
    return Plan(seeds, budget, least)


def ground_of(session: Session, name: str) -> dict[str, Any]:
    state = session.state(session.bench.symbols.by_name[name].module)
    return {"state": [state.name, state.digest], "map": session.game.digest}


def row_of(session: Session, name: str, plan: Plan, stops: tuple[str, ...] = ()) -> dict[str, Any]:
    budget = {"cases": plan.budget.cases, "work": plan.budget.allowed, "most": plan.budget.most, "least": plan.least}
    return {"seeds": list(plan.seeds), **budget, "stops": sorted(stops), **ground_of(session, name)}


def faults_row(session: Session, name: str, count: int | None, seed: int) -> dict[str, Any]:
    return {"budgets": json.loads(json.dumps([astuple(STEP), astuple(WHOLE)])), "count": count or [FAULTS_JUDGED, PLACES_PER_FAULT, MOST_FAULTS], "seed": seed, **ground_of(session, name)}
