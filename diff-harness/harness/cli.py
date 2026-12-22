from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Iterable, Sequence
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from pathlib import Path

from harness.arm import silence
from harness.battle import observed
from harness.battle.limits import IMPOSED
from harness.benches import BENCHES, Bench, Shard
from harness.core.build import prepare
from harness.core.driver import DriverFault
from harness.errors import Unavailable
from harness.report import Divergence, Outcome
from harness.rom import identify
from harness.workshop import Materials, Workshop

CONFORMS, DIVERGES, UNAVAILABLE = 0, 1, 2
SHOWN_DIVERGENCES = 5
PROGRAM = "python3 diff-harness/run.py"
BATTLE_BENCHES = ("formulas", "scouting", "rules", "scenes", "battles")
ROSTER_ORDER = ("bred", "gifts", "scouted", "leftovers")

_workshop: list[Workshop] = []


def _open_workshop(materials: Materials) -> None:
    _workshop[:] = [Workshop(materials)]


def _play(shard: Shard) -> tuple[Outcome, float]:
    started = time.process_time()
    outcome = BENCHES[shard.bench].play(_workshop[0], shard, lambda _: None)
    return outcome, time.process_time() - started


def _silenced(functions: Iterable[silence.Silenced]) -> list[str]:
    return [f"  not run {one.address:#010x}: {one.reason}" for one in functions]


def _limits() -> list[str]:
    return [
        *_silenced(silence.BATTLE), *(f"  imposed: {text}" for text in IMPOSED),
        "  lowest_wit_only counts the turns that conform only when every fighter picks its "
        "targets with the lowest wit.",
    ]


def _help() -> str:
    lines = ["benches:"]
    lines += [f"  {bench.name:<11}{bench.summary}" for bench in BENCHES.values()]
    lines += ["", "limits of the battle benches:", *_limits(), "", "limits of the roster bench:"]
    lines += _silenced(silence.FIELD)
    lines += [
        "", "exit status:", "  0  every bench conforms", "  1  a bench diverges",
        "  2  wrong usage or missing prerequisite",
    ]
    return "\n".join(lines)


def parse(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=PROGRAM, epilog=_help(), formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Compare the game code of a ROM with playdqmj1-core.",
    )
    parser.add_argument("rom", type=Path, help="the ROM, opened read-only")
    parser.add_argument("bench", nargs="*", help="benches to run, all of them by default")
    parser.add_argument("--case", help="replay this case of the only bench named, with its log")
    parser.add_argument("--core", type=Path, help="compare with this checkout of the core")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="processes to use")
    parser.add_argument("--export", type=Path, help="write the records the core tests read here")
    options = parser.parse_args(arguments)
    unknown = [name for name in options.bench if name not in BENCHES]
    if unknown:
        parser.error(f"unknown bench {', '.join(unknown)}, expected {', '.join(BENCHES)}")
    if options.case is not None and len(options.bench) != 1:
        parser.error("--case needs the name of one bench")
    if options.jobs < 1:
        parser.error("--jobs needs a positive number")
    options.bench = list(dict.fromkeys(options.bench)) or list(BENCHES)
    return options


def replay_command(options: argparse.Namespace, bench: str, case: str) -> str:
    core = f" --core {options.core}" if options.core else ""
    return f"{PROGRAM} {options.rom} {bench} --case {case}{core}"


def _show(divergences: Iterable[Divergence], options: argparse.Namespace, bench: str) -> None:
    divergences = list(divergences)
    for one in divergences[:SHOWN_DIVERGENCES]:
        print(f"  case {one.case}, {one.text()}")
        print(f"    replay: {replay_command(options, bench, one.case)}")
    if len(divergences) > SHOWN_DIVERGENCES:
        print(f"  {len(divergences) - SHOWN_DIVERGENCES} more cases diverge")


def _settle(bench: Bench, outcome: Outcome, seconds: float, options: argparse.Namespace) -> bool:
    outcome.divergences.sort(key=lambda one: one.case)
    verdict = "DIVERGES" if outcome.divergences else "OK"
    print(f"{bench.name} {verdict} {bench.headline(outcome.counts)} cpu={seconds:.1f}s", flush=True)
    _show(outcome.divergences, options, bench.name)
    return not outcome.divergences


def _export(directory: Path, bench: str, outcome: Outcome) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if bench == "scenes":
        text = observed.render(outcome.notes)
        (directory / "observed.txt").write_text(text, encoding="ascii")
    if bench == "roster":
        parts = sorted(outcome.notes, key=lambda key: (ROSTER_ORDER.index(key.split()[0]), key))
        lines = [line for part in parts for line in outcome.notes[part]]
        (directory / "team_cases.txt").write_text("\n".join(lines) + "\n", encoding="ascii")


def _run_all(options: argparse.Namespace, materials: Materials) -> bool:
    conforms = True
    pool = ProcessPoolExecutor(options.jobs, initializer=_open_workshop, initargs=(materials,))
    with pool:
        waiting: dict[str, list[Future]] = {
            name: [pool.submit(_play, shard) for shard in BENCHES[name].shards()]
            for name in options.bench
        }
        for name, futures in waiting.items():
            outcome, seconds = Outcome(), 0.0
            for future in as_completed(futures):
                part, spent = future.result()
                outcome.absorb(part)
                seconds += spent
            conforms &= _settle(BENCHES[name], outcome, seconds, options)
            if options.export:
                _export(options.export, name, outcome)
    return conforms


def _replay(options: argparse.Namespace, materials: Materials) -> bool:
    bench = BENCHES[options.bench[0]]
    shop, outcome, started = Workshop(materials), Outcome(), time.process_time()
    for shard in bench.locate(options.case):
        outcome.absorb(bench.play(shop, shard, print))
    return _settle(bench, outcome, time.process_time() - started, options)


def main(arguments: Sequence[str] | None = None) -> int:
    options = parse(arguments)
    started = time.monotonic()
    try:
        rom = identify(options.rom)
        print(f"rom region={rom.region} sha256={rom.sha256}", flush=True)
        materials = Materials.gather(prepare(options.core), rom.path)
        print(f"core {options.core or materials.revision}", flush=True)
        if set(options.bench) & set(BATTLE_BENCHES):
            print("\n".join(_limits()), flush=True)
        conforms = (_replay if options.case else _run_all)(options, materials)
    except (Unavailable, DriverFault) as error:
        print(f"error: {error}", file=sys.stderr)
        return UNAVAILABLE
    print(f"{'conforms' if conforms else 'diverges'} in {time.monotonic() - started:.1f}s")
    return CONFORMS if conforms else DIVERGES
