from __future__ import annotations

import hashlib
from dataclasses import asdict

from player.built import Built
from player.compare import EQUAL, Comparison
from player.exclusion import STREAM
from player.pace import Pace, slowest
from player.rules import Finding, Rules
from player.scene import Scene
from player.session import Checkpoint, fingerprint, live_objects

SCHEMA = 1


def _finding(one: Finding, values: bool) -> dict[str, object]:
    words = []
    for at, mine, other in one.words:
        words.append({"address": f"{at:#010x}"})
        if values:
            words[-1] |= {"original": f"{mine:#010x}", "other": f"{other:#010x}"}
    return {"what": one.what, "bytes": one.count, "words": words}


def _paced(one: Pace) -> dict[str, object]:
    lost, margins = one.lost(), one.margins()
    middle, worst = (round(value, 4) for value in margins) if margins else (None, None)
    return {
        "turns": len(one.turns), "lost": lost.total(), "median_margin": middle,
        "worst_margin": worst, "lost_at": [[frame, lost[frame]] for frame in sorted(lost)],
    }


def compared(
    result: Comparison, rules: Rules, built: Built | None, values: bool
) -> dict[str, object]:
    reached = {(one.module, one.address) for one in result.passages}
    slow = slowest(*result.paces)
    told = {
        "schema": SCHEMA, "scene": result.scene.name, "rom": rules.original.sha256,
        "verdict": result.verdict, "frames": result.scene.frames, "checkpoints": result.checkpoints,
        "equal": result.checkpoints - len(result.diverging), "pictures": len(result.pictures),
        "modules": sorted(result.modules),
        "divergences": [
            {"checkpoint": index, "frame": frame,
             "findings": [_finding(one, values) for one in findings]}
            for index, frame, findings in result.diverging
        ],
        "mute": result.mute, "instants": dict(result.kinds), "late": result.late,
        "rested_alone": result.rested_alone,
        "behind": asdict(result.behind) if result.behind else None,
        "unpaired": result.unpaired,
        "pace": {name: _paced(one) for name, one in zip(("original", "other"), result.paces)},
        "slowest": None if slow is None else {"frame": slow[0], "margin": round(slow[1], 4)},
    }
    if built is None:
        return told
    return told | {
        "built": built.cartridge.sha256, "set_aside": rules.set_aside(),
        "sound_written": rules.written,
        "exclusions": [
            {"name": one.name, "rule": one.rule, "bytes": one.span.size, "proof": one.proof,
             **asdict(rules.used[one.name])}
            for one in result.scene.exclusions
        ],
        "functions": [
            {"module": one.module, "address": f"{one.address:#010x}",
             "name": one.name, "passages": count}
            for one, count in result.passages.items()
        ],
        "numbers": [
            {"module": one.module, "address": f"{one.address:#010x}"} for one in built.numbers
        ],
        "moved": sum(not one.written for one in built.functions),
        "absent": [
            {"module": module, "address": f"{address:#010x}"}
            for module, address in result.scene.reaches if (module, address) not in reached
        ],
    }


def _divergence_lines(told: dict[str, object]) -> list[str]:
    if not told["divergences"]:
        return []
    first = told["divergences"][0]
    lines = [f"  {len(told['divergences'])} checkpoints diverge, the first at checkpoint "
             f"{first['checkpoint']}, frame {first['frame']}"]
    for one in first["findings"]:
        lines.append(f"  {one['what']}: {one['bytes']} differ")
        lines += [f"    {' '.join(word.values())}" for word in one["words"]]
    return lines


def _behind_line(told: dict[str, object]) -> str:
    behind = told["behind"]
    pictures = "1 picture" if behind["pictures"] == 1 else f"{behind['pictures']} pictures"
    where = f"at turn {behind['turn']}, picture {behind['frame']}"
    if behind["turns"] > 1:
        where = f"in {behind['turns']} turns, the first {where}"
    return f"  {told['scene']} loses {pictures} more than the original, {where}"


def _pace_lines(told: dict[str, object]) -> list[str]:
    original, other = told["pace"]["original"], told["pace"]["other"]
    lines = [f"  pictures lost: {original['lost']}, then {other['lost']}"]
    if None not in (original["median_margin"], other["median_margin"]):
        lines[0] += "; margin of the main loop, in pictures: "
        lines[0] += ", ".join(
            f"{name} {original[key]:.4f}, then {other[key]:.4f}"
            for name, key in (("median", "median_margin"), ("worst", "worst_margin"))
        )
    if told["slowest"]:
        lines.append(f"  the turn that slows down most gives up {told['slowest']['margin']:.4f} "
                     f"pictures of margin, at picture {told['slowest']['frame']}")
    if told["behind"]:
        lines.append(_behind_line(told))
    lines += [f"  {told['scene']} does not keep the turns of the original, {reason}"
              for reason in told["unpaired"]]
    return lines


def _exclusion_line(one: dict[str, object]) -> str:
    if one["rule"] == STREAM:
        return (f"  one block of music apart: {one['name']}, at most {one['most_bytes']} bytes "
                f"judged against the cartridge, at {one['checkpoints']} checkpoints")
    line = (f"  excluded: {one['name']}, at most {one['most_bytes']} bytes of {one['bytes']}, "
            f"at {one['checkpoints']} checkpoints")
    return line + (f", up to {one['live_words']} live words" if one["live_words"] else "")


def _function_lines(told: dict[str, object]) -> list[str]:
    functions = told["functions"]
    reached = [one for one in functions if one["passages"]]
    lines = [f"  functions written={len(functions)} reached={len(reached)} "
             f"originals moved={told['moved']}"]
    lines += [f"    {one['name']} {one['passages']}" for one in reached]
    silent = [one["name"] for one in functions if one["passages"] == 0]
    blind = [one["name"] for one in functions if one["passages"] is None]
    lines += [f"  written, no passage counted: {', '.join(silent)}"] if silent else []
    lines += [f"  written without a counter: {', '.join(blind)}"] if blind else []
    for name, what in (
        ("numbers", "read as numbers, inside a moved function"),
        ("absent", "expected by the scene, not written"),
    ):
        places = [f"{one['module']} {one['address']}" for one in told[name]]
        lines += [f"  {what}: {', '.join(places)}"] if places else []
    return lines


def lines(told: dict[str, object]) -> list[str]:
    out = [f"{told['scene']} {told['verdict']} frames={told['frames']} "
           f"checkpoints={told['checkpoints']} equal={told['equal']} "
           f"pictures={told['pictures']} modules={','.join(told['modules'])}"]
    out[0] += "".join(f" {kind}={count}" for kind, count in sorted(told["instants"].items()))
    out += _divergence_lines(told) + _pace_lines(told)
    if told["late"]:
        most = max(told["late"], key=abs)
        many = len(told["late"])
        out.append(f"  not at the same picture at {many} checkpoints, by {most} at most")
    if told["rested_alone"]:
        out.append(f"  rests where the original does not, at {told['rested_alone']} checkpoints")
    out += [f"  proves nothing: {reason}" for reason in told["mute"]]
    if "built" not in told:
        return out
    aside = told["set_aside"]
    out.append(f"  set aside: placed code={aside['code']} bytes, "
               f"counters={aside['counters']} bytes, "
               f"pointers to moved code={aside['pointers']}")
    out += [_exclusion_line(one) for one in told["exclusions"] if one["checkpoints"]]
    if told["sound_written"]:
        out.append(f"  sound compared after all: {told['sound_written']}")
    idle = [one["name"] for one in told["exclusions"] if not one["checkpoints"]]
    out += [f"  exclusions without use here: {', '.join(idle)}"] if idle else []
    return out + _function_lines(told)


def recorded(scene: Scene, one: Checkpoint) -> dict[str, object]:
    def short(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    return {
        "checkpoint": one.index, "frame": one.frame, "instant": one.kind,
        "waited": one.waited, "modules": list(one.modules),
        "picture": short(one.picture),
        "objects": {
            each.name: short(each.span.cut(one.memory))
            for each in live_objects(scene, one.modules)
        },
        "expected": fingerprint(scene, one),
        "memory": {name: short(data) for name, data in one.memory.items()},
    }


def succeeded(told: dict[str, object]) -> bool:
    return told["verdict"] == EQUAL
