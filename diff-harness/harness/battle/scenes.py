from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from harness.arm.machine import ArmFault
from harness.battle import observed
from harness.battle.match import Match
from harness.battle.model import RESISTANCE_COUNT, SCRIPT_ACTIONS, Battle, Fighter, Mode, Order
from harness.core.driver import DriverFault
from harness.report import Difference, Divergence, Outcome, fault

RULE_SIZE, ITEM_SIZE, ITEM_HEADER = 8, 92, 8
RULE_TABLES = ("DamageTbl.bin", "DamageItemTbl.bin")
ITEM_TABLE = "ItemTbl.bin"
STAT_COUNT, INSTINCT = 10, 10
LEAST_SCENES, LEAST_TURNS = 429, 1_510


@dataclass
class Scene:
    name: str
    mode: Mode
    seed: tuple[int, int]
    teams: tuple[list[Fighter], list[Fighter]] = field(default_factory=lambda: ([], []))
    items: tuple[dict[int, int], dict[int, int]] = field(default_factory=lambda: ({}, {}))
    turns: list[tuple[Order, ...]] = field(default_factory=list)
    asked: dict[int, tuple[int, ...]] = field(default_factory=dict)

    def battle(self) -> Battle:
        return Battle(tuple(map(tuple, self.teams)), self.mode, self.seed, self.items)


@dataclass
class SceneBook:
    tables: dict[str, bytes] = field(default_factory=dict)
    scenes: list[Scene] = field(default_factory=list)


def _fighter(words: list[str]) -> tuple[int, Fighter]:
    side, *numbers = map(int, words)
    first = STAT_COUNT + 2 + SCRIPT_ACTIONS
    end = first + RESISTANCE_COUNT
    return side, Fighter(
        *numbers[:STAT_COUNT], tuple(numbers[first:end]), tuple(numbers[end:]),
        numbers[INSTINCT], numbers[INSTINCT + 1], tuple(numbers[INSTINCT + 2 : first]),
    )


def _orders(words: list[str]) -> tuple[Order, ...]:
    groups = (words[start : start + 4] for start in range(0, len(words), 4))
    return tuple(
        Order(int(actor), int(target), int(id), kind) for actor, target, kind, id in groups
    )


def parse(text: str) -> SceneBook:
    book = SceneBook()
    for line in text.splitlines():
        entry, *words = line.split()
        if entry == "table":
            book.tables[words[0]] = bytes.fromhex(words[1])
        elif entry == "scene":
            mode, counter, value, name = words
            book.scenes.append(Scene(name, Mode(int(mode)), (int(counter), int(value))))
        elif entry == "fighter":
            side, fighter = _fighter(words)
            book.scenes[-1].teams[side].append(fighter)
        elif entry == "item":
            side, item, count = map(int, words)
            book.scenes[-1].items[side][item] = count
        elif entry == "turn":
            book.scenes[-1].turns.append(_orders(words))
        elif entry == "judge":
            scene = book.scenes[-1]
            scene.asked[len(scene.turns)] = tuple(map(int, words))
        else:
            raise DriverFault(f"unknown scene entry {entry}")
    return book


def playable_tables(book: SceneBook, rom_tables: Mapping[str, bytes]) -> dict[str, bytes]:
    tables = dict(book.tables)
    for name in RULE_TABLES:
        tables[name] = _with_routines(tables[name], rom_tables[name])
    rows, rom_items = tables[ITEM_TABLE][ITEM_HEADER:], rom_tables[ITEM_TABLE]
    tables[ITEM_TABLE] = b"".join(
        (rom_items[:ITEM_HEADER], rows, rom_items[ITEM_HEADER + len(rows) :])
    )
    return tables


def _with_routines(table: bytes, rom_table: bytes) -> bytes:
    routines: dict[int, bytes] = {}
    for start in range(0, len(rom_table) - RULE_SIZE + 1, RULE_SIZE):
        routines.setdefault(rom_table[start], rom_table[start + 1 : start + 4])
    whole = bytearray(table)
    for start in range(0, len(table), RULE_SIZE):
        whole[start + 1 : start + 4] = routines.get(table[start], bytes(3))
    return bytes(whole)


def _draws(match: Match) -> int:
    return sum(int(match.seen[name].split(":")[0]) for name in ("solo", "synced"))


def _judge(match: Match, slot: int, tactic: int, *skills: int) -> tuple[str, tuple]:
    match.keep()
    told, differences = [], ()
    for skill in skills:
        before = match.stage.draws()
        found = match.judge_skill(slot, tactic, skill)
        told.append(f"{match.stage.latest_score()}:{match.stage.draws() - before}")
        differences = differences or found
        match.rewind()
    return f" | {slot} thinks {' '.join(told)}", differences


def play_scene(match: Match, scene: Scene, recorded: list[str] | None, narrate) -> Outcome:
    outcome = Outcome()
    described: list[str] = []
    diverged = False
    match.start(scene.battle())
    for number, orders in enumerate(scene.turns, 1):
        place, before = f"turn {number}", _draws(match)
        try:
            differences = match.play(*orders)
        except (ArmFault, DriverFault) as error:
            outcome.divergences.append(fault(scene.name, place, error))
            return outcome
        described.append(observed.describe(match.seen, _draws(match) - before))
        if number in scene.asked:
            text, mistaken = _judge(match, *scene.asked[number])
            described[-1] += text
            differences = differences or mistaken
        narrate(f"{place}: {described[-1]}\n  {match.events()}")
        if differences and not diverged:
            outcome.divergences.append(Divergence(scene.name, place, differences))
            diverged = True
        outcome.counts["actions"] += len(match.stage.deeds.performed)
    outcome.counts["scenes"] += 1
    outcome.counts["turns"] += len(described)
    outcome.notes[scene.name] = described
    if described != recorded:
        outcome.divergences.append(_stale_record(scene.name, described, recorded or []))
    return outcome


def _stale_record(name: str, described: list[str], recorded: list[str]) -> Divergence:
    turns = range(max(len(described), len(recorded)))
    wanted = {f"turn {turn + 1}": line for turn, line in enumerate(described)}
    found = {f"turn {turn + 1}": line for turn, line in enumerate(recorded)}
    names = (f"turn {turn + 1}" for turn in turns)
    return Divergence(name, "observed.txt of the core", tuple(
        Difference(place, wanted.get(place, "absent"), found.get(place, "absent"))
        for place in names if wanted.get(place) != found.get(place)
    ))


def play_scenes(
    match: Match, book: SceneBook, record: str, only: str | None, narrate
) -> Outcome:
    recorded = observed.parse(record)
    outcome = Outcome()
    for scene in book.scenes:
        if only in (None, scene.name):
            outcome.absorb(play_scene(match, scene, recorded.get(scene.name), narrate))
    if only is None:
        outcome.divergences += unknown_records(book, record)
    return outcome


def unknown_records(book: SceneBook, record: str) -> tuple[Divergence, ...]:
    known = {scene.name for scene in book.scenes}
    missing = [name for name in observed.parse(record) if name not in known]
    return tuple(
        Divergence(name, "observed.txt of the core", (Difference("scene", "a scene", "absent"),))
        for name in missing
    )
