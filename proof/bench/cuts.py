from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from bench.chosen import NOT_C, OPEN, SAME, Chosen, Planted
from bench.elf import read_elf
from bench.errors import Refused
from bench.files import read_text
from bench.joint import FOREIGN, GIVEN, KEPT, REFUSED, SURVIVED, TOGETHER, Joint, Lesser, Play, ranked, texts_of, why_not_c
from bench.program import Unit
from bench.residue import Residue
from bench.restored import checks_of
from bench.source import Edit, Fault
from bench.tree import LARGEST_SOURCE, Built
from bench.widest import FREELY, QUIET, UNPAIRED, Widest

if TYPE_CHECKING:
    from bench.parsed import File
    from bench.session import Session
    from bench.trials import Trials
    from bench.wider import Wider

CLOSING, SHOWN, FITTING = TOGETHER << 1, 16, -1


class Compiled:
    def __init__(self, session: Session, is_foreign: Callable[[str, str, int], bool]) -> None:
        self.session, self.is_foreign = session, is_foreign

    def _read(self, path: Path) -> str:
        return read_text(self.session.tree.root / path, LARGEST_SOURCE)

    def unit(self, name: str, places: Iterable[tuple[str, Edit]], is_played: bool) -> Unit | None:
        texts = texts_of(places, self._read)
        try:
            return self.of_texts(name, texts, QUIET, is_played)[0]
        except Refused as error:
            if self._why(name, error) != FOREIGN:
                raise
            return self.of_texts(name, texts, (*QUIET, *UNPAIRED), is_played)[0]

    def _why(self, name: str, error: Refused) -> str:
        return why_not_c(error, self.session.bench.symbols, lambda path, line: self.is_foreign(name, path, line))

    def of_texts(self, name: str, texts: dict[Path, str], options: tuple[str, ...], is_played: bool) -> tuple[Unit | None, bytes]:
        bench = self.session.bench
        source = bench.program.unit(name).source
        content, text = self.session.tree.compile_changed(source, texts, options, is_played)
        changed = Unit(Built(source, read_elf(str(source), content), lambda: text), bench.symbols)
        return (changed if name in changed.elf.functions else None), content

    def sorted_out(self, planted: Planted) -> str:
        try:
            changed = self.unit(planted.name, (place for each in planted.faults for place in each.places), False)
        except Refused as error:
            return self._why(planted.name, error)
        if changed is None:
            return NOT_C
        mark = changed.closure(planted.name).fingerprint
        return SAME if mark == self.ours(planted.name) else f"{OPEN} {mark}"

    def ours(self, name: str) -> str:
        return self.session.bench.program.unit(name).closure(name).fingerprint

    def lessened(self, planted: Planted) -> str:
        def mark_of(places: Iterable[tuple[str, Edit]]) -> str | None:
            try:
                changed = self.unit(planted.name, places, False)
            except Refused:
                return None
            return None if changed is None else changed.closure(planted.name).fingerprint

        ranks, mark = Lesser(planted.faults, mark_of).kept(self.ours(planted.name))
        return " ".join((KEPT, mark[:SHOWN], *map(str, sorted(ranks))))

    def fits(self, planted: Planted) -> str:
        checks, wide = checks_of(planted.fault.restored), [place for each in planted.more for place in each.places]
        try:
            found = [self.unit(planted.name, places, False) for places in (wide, [*wide, *checks])] if checks else []
        except Refused:
            return OPEN
        marks = {each.closure(planted.name).fingerprint for each in found if each is not None}
        return SAME if len(marks) == 1 and None not in found else OPEN


class Closing:
    def __init__(self, compiled: Compiled, name: str, files: list[File], wider: Wider) -> None:
        self.compiled, self.name = compiled, name
        bodies: dict[str, list[tuple[int, int]]] = {}
        masks: dict[str, list[Edit]] = {}
        for file, each, first, last in wider.own:
            bodies.setdefault(file.path, []).append((first, last))
            masks.setdefault(file.path, []).extend(edit for fault in wider.masks(file, each, first, last) for _, edit in fault.places)
        self.widest = Widest(files, bodies, masks)

    def told(self, planted: Planted) -> str:
        try:
            found = {each for keeps in ((False, True) if self.widest.aims else (False,)) for each in self._cuts(keeps)}
        except Refused as error:
            return json.dumps([["", 0, f"the widest form of its C cannot be read: {error}"]])
        return json.dumps([[path, line, f"{width} bits are kept by no type and no mask that is known here"] for path, line, width in sorted(found)])

    def _cuts(self, keeps: bool) -> set[tuple[str, int, int]]:
        session = self.compiled.session
        changed, content = self.compiled.of_texts(self.name, self.widest.texts(keeps), FREELY, False)
        source = session.bench.program.unit(self.name).source
        if changed is None:
            raise Refused(source, 0, f"{self.name} is gone")
        placed = session.bench.program.place(self.name, changed)
        residue, lines = Residue(placed), session.tree.lines(content, source)
        found = set()
        for address, width in residue.cuts() | (set() if keeps else residue.loads()):
            low, _, label = max((each for each in placed.labels if each[0] <= address), default=(0, 0, ""))
            if (label, address - low) in lines:
                found.add((*lines[label, address - low], width))
        return found


class Cuts:
    def __init__(self, name: str, compiled: Compiled, trials: Trials, play: Play, known: dict[int, str]) -> None:
        self.name, self.compiled, self.play, self.known, self.trials = name, compiled, play, known, trials
        self.ours = compiled.ours(name)
        self.named: list[tuple[str, str]] = []
        self.crashed: list[str] = []
        self.more = self.proved = self.refused = 0

    def _answers(self, widths: list[Planted], chosen: Chosen, after: int) -> dict[int, str]:
        judged = {self.known[each.rank - after].partition(" ")[2]: self.known.get(each.rank, "") for each in chosen.planted}
        found = {each.rank: self.known.get(each.rank, "") for each in widths}
        return {rank: judged.get(answer.partition(" ")[2], "") if answer.startswith(OPEN) else answer for rank, answer in found.items()}

    def run(self, places: list[Planted], chosen: Chosen, after: int, closing: Closing) -> None:
        widths = [each for each in places if each.fault.is_width]
        answers = self._answers(widths, chosen, after)
        refused, survived = ({self.known[each.rank].partition(" ")[2] for each in widths if answers[each.rank].startswith(kind)} for kind in (REFUSED, SURVIVED))
        joint = Joint(self.name, self.play, self.known, self.compiled.sorted_out, self.trials.step, refused, survived, self.trials.learn, self.trials.replay)
        group = [each.fault for each in widths if answers[each.rank] not in (REFUSED, GIVEN, "")]
        group += [each for planted in widths if answers[planted.rank] == REFUSED for each in self._other(joint, planted.fault)]
        single = {each.fault.edits: answers[each.rank].partition(" ")[2] for each in widths if answers[each.rank].startswith(SURVIVED)}
        kept = self._settled(joint, joint.grown([], group), single)
        self._name(joint, kept, single)
        self._leave(joint, kept, single)
        self.refused = len(set(single.values()) - {mark for mark, _ in self.named}) - self.proved
        self._close(joint, closing)
        self.crashed += joint.crashed
        self.more = len(self.named) + self.proved + self.refused - len(set(single.values()))

    def _lessened(self, joint: Joint, kept: list[Fault]) -> list[str]:
        planted = ranked(self.name, kept)
        return joint.answer(self.compiled.lessened, replace(planted, rank=planted.rank + 2)).split()

    def _whole(self, faults: list[Fault]) -> Planted:
        planted = ranked(self.name, faults)
        return replace(planted, rank=planted.rank + 3)

    def _alone(self, joint: Joint, single: dict[tuple[str, tuple[Edit, ...]], str]) -> list[Planted]:
        return [self._whole([each]) for each, met in joint.left.items() if met != NOT_C and each.edits in single]

    def _settled(self, joint: Joint, kept: list[Fault], single: dict[tuple[str, tuple[Edit, ...]], str]) -> list[Fault]:
        while kept and len(self._lessened(joint, kept)) > 2:
            planted = self._whole(kept)
            self.play(self.trials.whole, [planted, *self._alone(joint, single)])
            answer = joint.answer(self.trials.whole, planted)
            if not answer.startswith(REFUSED):
                break
            joint.refuse(kept, answer)
            kept = joint.grown([], kept)
        return kept

    def _leave(self, joint: Joint, kept: list[Fault], single: dict[tuple[str, tuple[Edit, ...]], str]) -> None:
        for fault, met in joint.left.items():
            if met == NOT_C and not self._fits(joint, kept, fault):
                told = f"{_place(fault)}: {NOT_C}"
                self.named.append((self._mark(told), told))
        alone = self._alone(joint, single)
        causes = self.play(self.trials.whole, alone)
        self.crashed += causes.values()
        self.named += [(single[each.fault.edits], _place(each.fault)) for each in alone if self.known.get(each.rank, "").startswith(SURVIVED)]

    def _fits(self, joint: Joint, kept: list[Fault], fault: Fault) -> bool:
        return bool(fault.restored) and joint.answer(self.compiled.fits, ranked(self.name, [fault, *kept], FITTING)) == SAME

    @staticmethod
    def _other(joint: Joint, fault: Fault) -> list[Fault]:
        return [each for each in fault.turned() if joint.met([each]) in (SAME, SURVIVED)][:1]

    def _mark(self, told: str) -> str:
        return hashlib.sha256(f"{self.ours} {told}".encode()).hexdigest()[:SHOWN]

    def _name(self, joint: Joint, kept: list[Fault], single: dict[tuple[str, tuple[Edit, ...]], str]) -> None:
        if not kept:
            return
        told = self._lessened(joint, kept)
        if told[0] != KEPT:
            return
        named = [kept[int(rank)] for rank in told[2:]]
        self.named += [(single.get(each.edits, told[1]), _place(each)) for each in named]
        self.proved = len({single[each.edits] for each in kept if each.edits in single} - {mark for mark, _ in self.named})

    def _close(self, joint: Joint, closing: Closing) -> None:
        answer = joint.answer(closing.told, Planted(self.name, CLOSING, Fault(self.name, 0, 0, "", 0, "")))
        for path, line, cause in json.loads(answer) if answer != REFUSED else ():
            told = f"{path}:{line}: {cause}"
            self.named.append((self._mark(told), told))


def _place(fault: Fault) -> str:
    return f"{fault.path}:{fault.line}: {fault.shown}"
