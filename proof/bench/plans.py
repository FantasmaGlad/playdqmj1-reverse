from __future__ import annotations

import math
from typing import Any

from bench.judge import LEAST_REAL, PLANS, REAL, Plan
from bench.search import Budget
from bench.session import Session

FAULTS_JUDGED, FAULTS_SEED = 10, 1
PLACES_PER_FAULT, MOST_FAULTS = 10, 60


def faults_wanted(places: int) -> int:
    return min(max(FAULTS_JUDGED, math.ceil(places / PLACES_PER_FAULT)), MOST_FAULTS)


def plan_for(session: Session, mode: str) -> Plan:
    choice, plan = session.choice, PLANS[mode]
    budget = Budget(choice.cases or plan.budget.cases, choice.seconds or plan.budget.seconds, plan.budget.work, plan.budget.most)
    seeds = tuple(range(choice.seed, choice.seed + len(plan.seeds))) if choice.seed else plan.seeds
    return Plan(seeds, budget, plan.least if mode == REAL else max(budget.cases, LEAST_REAL))


def ground_of(session: Session, name: str) -> dict[str, Any]:
    state = session.state(session.bench.symbols.by_name[name].module)
    return {"state": [state.name, state.digest], "map": session.game.digest}


def row_of(session: Session, name: str, plan: Plan, stops: tuple[str, ...] = ()) -> dict[str, Any]:
    budget = {"cases": plan.budget.cases, "work": plan.budget.work, "most": plan.budget.most, "least": plan.least}
    return {"seeds": list(plan.seeds), **budget, "stops": sorted(stops), **ground_of(session, name)}


def faults_row(session: Session, name: str, count: int | None, seed: int) -> dict[str, Any]:
    return {"count": count or [FAULTS_JUDGED, PLACES_PER_FAULT, MOST_FAULTS], "seed": seed, **ground_of(session, name)}
