from __future__ import annotations

import argparse
import os
import shlex
import sys
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from pathlib import Path

from harness.arm import silence
from harness.battle import observed
from harness.battle.limits import COUNTED, IMPOSED, NOT_COMPARED
from harness.benches import BENCHES, Bench, Shard
from harness.core.build import prepare
from harness.core.driver import DriverFault
from harness.errors import Unavailable
from harness.report import Divergence, Outcome, pairs
from harness.rom import identify
from harness.roster.limits import RULED
from harness.verdict import Verdict, conclusion, conform, judge
from harness.workshop import Materials, Workshop

CONFORMS, DIVERGES, UNAVAILABLE = 0, 1, 2
SHOWN_DIVERGENCES = 5
PROGRAM = "python3 diff-harness/run.py"
BATTLE_BENCHES = ("formulas", "scouting", "rules", "scenes", "battles")
EXPORTED = frozenset(("scenes", "roster"))
ROSTER_ORDER = ("bred", "gifts", "scouted", "leftovers")

_workshop: list[Workshop] = []


def _open_workshop(materials: Materials) -> None:
    _workshop[:] = [Workshop(materials)]


def _keep_quiet(_text: str) -> None:
    pass


def _play(shard: Shard) -> tuple[Outcome, float]:
    started = time.process_time()
    outcome = BENCHES[shard.bench].play(_workshop[0], shard, _keep_quiet)
    return outcome, time.process_time() - started


def _silenced(functions: Iterable[silence.Silenced]) -> list[str]:
    return [f"  not run {one.address:#010x}: {one.reason}" for one in functions]


def _battle_limits() -> list[str]:
    return [
        *_silenced(silence.BATTLE), *(f"  imposed: {text}" for text in IMPOSED),
        *(f"  not compared: {text}" for text in NOT_COMPARED), *(f"  {text}" for text in COUNTED),
    ]


def _roster_limits() -> list[str]:
    return [*_silenced(silence.FIELD), *(f"  ruled: {text}" for text in RULED)]


def _help() -> str:
    lines = ["benches:"]
    lines += [f"  {bench.name:<11}{bench.summary}" for bench in BENCHES.values()]
    lines += ["", "limits of the battle benches:", *_battle_limits(), ""]
    lines += ["limits of the roster bench:", *_roster_limits()]
    gaps = [bench for bench in BENCHES.values() if bench.gap]
    lines += ["", "known gaps of the core, whose cases and values are frozen:"]
    lines += [
        f"  {bench.name}, {flaw.name}: {flaw.reason}" for bench in gaps for flaw in bench.gap.flaws
    ]
    lines += [
        "", "exit status:",
        "  0  every bench conforms, KNOWN_GAP being a gap of the core that has not changed",
        "  1  a bench diverges, a known gap has changed or a case was not played",
        "  2  wrong usage, a case that does not exist or a missing prerequisite",
    ]
    return "\n".join(lines)


def parse(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=PROGRAM, epilog=_help(), formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Compare the game code of a ROM with playdqmj1-core.",
    )
    parser.add_argument("rom", type=Path, help="the ROM, opened read-only")
    parser.add_argument("bench", nargs="*", help="benches to run, all of them by default")
    parser.add_argument("--case", help="replay this case or kind of the only bench named")
    parser.add_argument("--core", type=Path, help="compare with this checkout of the core")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="processes to use")
    parser.add_argument("--export", type=Path, help="write the records the core tests read here")
    options = parser.parse_args(arguments)
    unknown = [name for name in options.bench if name not in BENCHES]
    if unknown:
        parser.error(f"unknown bench {', '.join(unknown)}, expected {', '.join(BENCHES)}")
    if options.case is not None and len(options.bench) != 1:
        parser.error("--case needs the name of one bench")
    if options.export and options.case is not None:
        parser.error("--export needs whole benches, not --case")
    if options.jobs < 1:
        parser.error("--jobs needs a positive number")
    options.bench = list(dict.fromkeys(options.bench)) or list(BENCHES)
    if options.export and not EXPORTED & set(options.bench):
        parser.error(f"--export needs one of the benches {', '.join(sorted(EXPORTED))}")
    return options


def replay_command(options: argparse.Namespace, bench: str, case: str) -> str:
    core = f" --core {shlex.quote(str(options.core))}" if options.core else ""
    return f"{PROGRAM} {shlex.quote(str(options.rom))} {bench} --case {case}{core}"


def _show(divergences: Iterable[Divergence], options: argparse.Namespace, bench: str) -> None:
    divergences = list(divergences)
    for one in divergences[:SHOWN_DIVERGENCES]:
        print(f"  case {one.case}, {one.text()}")
        print(f"    replay: {replay_command(options, bench, one.case)}")
    if len(divergences) > SHOWN_DIVERGENCES:
        print(f"  {len(divergences) - SHOWN_DIVERGENCES} more cases diverge")


def _settle(
    bench: Bench, outcome: Outcome, seconds: float, options: argparse.Namespace, whole: bool = True
) -> Verdict:
    outcome.divergences.sort(key=lambda one: one.case)
    verdict, told = judge(bench, outcome, whole)
    headline = bench.headline(outcome.counts)
    if bench.gap:
        fallbacks = Counter(one.fallback for one in outcome.divergences if one.fallback)
        found = ("diverging", len(outcome.divergences)), *sorted(fallbacks.items())
        headline += f" {pairs(found)}"
    print(f"{bench.name} {verdict.value} {headline} cpu={seconds:.1f}s", flush=True)
    for line in told:
        print(f"  {line}")
    unexpected = outcome.divergences
    if whole and bench.gap:
        unexpected = bench.gap.suspects(unexpected)
    _show(unexpected, options, bench.name)
    return verdict


def _export(directory: Path, bench: str, outcome: Outcome) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if bench == "scenes":
        text = observed.render(outcome.notes)
        (directory / "observed.txt").write_text(text, encoding="ascii")
    if bench == "roster":
        parts = sorted(outcome.notes, key=lambda key: (ROSTER_ORDER.index(key.split()[0]), key))
        lines = [line for part in parts for line in outcome.notes[part]]
        (directory / "team_cases.txt").write_text("\n".join(lines) + "\n", encoding="ascii")


def _run_all(options: argparse.Namespace, materials: Materials) -> dict[str, Verdict]:
    verdicts = {}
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
            verdicts[name] = _settle(BENCHES[name], outcome, seconds, options)
            if options.export:
                _export(options.export, name, outcome)
    return verdicts


def _replay(options: argparse.Namespace, materials: Materials) -> dict[str, Verdict]:
    bench = BENCHES[options.bench[0]]
    outcome, started = Outcome(), time.process_time()
    with Workshop(materials) as shop:
        for shard in bench.locate(options.case):
            outcome.absorb(bench.play(shop, shard, print if shard.only else _keep_quiet))
    if not outcome.divergences and not bench.compares(outcome.counts):
        raise Unavailable(f"{bench.name} compares nothing in case {options.case}")
    seconds = time.process_time() - started
    return {bench.name: _settle(bench, outcome, seconds, options, whole=False)}


def _judge_benches(options: argparse.Namespace, materials: Materials) -> dict[str, Verdict]:
    if set(options.bench) & set(BATTLE_BENCHES):
        print("\n".join(_battle_limits()), flush=True)
    if "roster" in options.bench:
        print("\n".join(_roster_limits()), flush=True)
    return (_run_all if options.case is None else _replay)(options, materials)


def main(arguments: Sequence[str] | None = None) -> int:
    options = parse(arguments)
    started = time.monotonic()
    try:
        rom = identify(options.rom)
        print(f"rom region={rom.region} sha256={rom.sha256}", flush=True)
        with prepare(options.core) as build:
            print(f"core {build.core}", flush=True)
            verdicts = _judge_benches(options, Materials.gather(build, rom.path))
    except (Unavailable, DriverFault) as error:
        print(f"error: {error}", file=sys.stderr)
        return UNAVAILABLE
    print(f"{conclusion(verdicts)} in {time.monotonic() - started:.1f}s")
    return CONFORMS if conform(verdicts) else DIVERGES
