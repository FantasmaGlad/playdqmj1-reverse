from __future__ import annotations

from collections.abc import Mapping

from harness.arm.addresses import EFFECTS, STAGES
from harness.battle.model import MEMBER_SLOTS
from harness.battle.snapshot import Snapshot


def _column(seen: Snapshot, name: str) -> str:
    return " ".join(seen.get(f"{slot}.{name}", "-") for slot in MEMBER_SLOTS)


def _conditions(seen: Snapshot) -> list[str]:
    shown = []
    for slot in MEMBER_SLOTS:
        for name in ("tension", *EFFECTS, *STAGES, "learned"):
            value = seen.get(f"{slot}.{name}", "0")
            if value not in ("0", "0:0"):
                shown.append(f"{slot} {name} {value}")
    blown = (side for side in (0, 1) if seen[f"side{side}.headwind"] == "1")
    return shown + [f"side {side} headwind" for side in blown]


def describe(seen: Snapshot, draws: int) -> str:
    columns = (_column(seen, "hp"), _column(seen, "mp"), str(draws), ", ".join(_conditions(seen)))
    return " | ".join(columns).rstrip()


def parse(text: str) -> dict[str, list[str]]:
    recorded: dict[str, list[str]] = {}
    for line in text.splitlines():
        if line.startswith("["):
            recorded[line.strip("[]")] = turns = []
        else:
            turns.append(line)
    return recorded


def render(recorded: Mapping[str, list[str]]) -> str:
    return "".join(
        f"{line}\n" for name, turns in recorded.items() for line in (f"[{name}]", *turns)
    )
