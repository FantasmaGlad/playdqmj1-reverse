from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator

from batching.csource import CONSTANT
from batching.faults import JUSTIFIED, ORDER, TYPE, Fault, Planter
from batching.gamemap import Place
from batching.listing import ALWAYS, Images, Listing

COMPARED = re.compile(r"cmp\w*\t(?P<register>\w+), (?:#(?P<value>\d+)|(?P<other>\w+)$)")
COPIED = re.compile(r"mov\w*\t(?P<register>\w+), (?P<from>[a-z]\w*)$")
REGISTER = re.compile(r"\b(?:r\d+|sl|fp|ip|sp|lr|pc)\b")
RANK = re.compile(r"parameter (\d+) ")
SILENT, SAVED = ("cmp", "cmn", "stm", "str", "teq", "tst"), "push"
LISTED, PAIRED = ("ldm", "pop"), ("ldrd", "smlal", "smull", "umlal", "umull")
CLOBBERED = ("r0", "r1", "r2", "r3", "ip")
REGISTERS = 4
MOST_PLACES = 4


def _moved(text: str) -> tuple[set[str], set[str]]:
    name, _, operands = text.partition("\t")
    words = REGISTER.findall(operands)
    if name.startswith(SAVED):
        return set(), set()
    if name.startswith(LISTED):
        base, _, listed = operands.partition("{")
        return set(REGISTER.findall(listed)), set(REGISTER.findall(base))
    count = 0 if name.startswith(SILENT) else 2 if name.startswith(PAIRED) else 1
    return set(words[:count]), set(words[count:])


def _sources(listing: Listing) -> dict[int, list[int]]:
    found = defaultdict(list)
    for at in sorted(listing.reached):
        line = listing.lines[at]
        leads = [line.target] if line.target is not None and not line.is_call else [*listing.tables.get(at, ())]
        for each in [*leads, *([at + 4] if not line.leaves or line.condition != ALWAYS else [])]:
            found[each].append(at)
    return found


def filled_at(listing: Listing, at: int, register: str) -> set[int]:
    sources, todo, seen, found = _sources(listing), [(at, register)], set(), set()
    while todo:
        here = todo.pop()
        if here in seen:
            continue
        seen.add(here)
        for before in sources[here[0]]:
            line, copied = listing.lines[before], COPIED.match(listing.lines[before].text)
            is_filled = here[1] in (CLOBBERED if line.is_call else _moved(line.text)[0])
            if is_filled and copied is None:
                found.add(before)
            elif is_filled and copied is not None:
                todo.append((before, copied["from"]))
            if not is_filled or line.condition != ALWAYS:
                todo.append((before, here[1]))
    return found


def used_at(listing: Listing, register: str) -> int | None:
    held = {register}
    for at in sorted(listing.reached):
        line, copied = listing.lines[at], COPIED.match(listing.lines[at].text)
        written, read = (set(CLOBBERED), set()) if line.is_call else _moved(line.text)
        is_copy = copied is not None and copied["from"] in held
        if held & read and not is_copy:
            return at
        held -= written if line.condition == ALWAYS else set()
        held |= {copied["register"]} if copied is not None and is_copy else set()
    return None


def _joined(places: dict[int, str]) -> str:
    shown = [f"{at:#010x} ({places[at]})" for at in sorted(places)]
    return ", ".join(shown[:MOST_PLACES] + ([f"and {len(shown) - MOST_PLACES} more"] if len(shown) > MOST_PLACES else []))


class Proofs:
    def __init__(self, planter: Planter, images: Images) -> None:
        self.planter, self.images = planter, images

    def told(self, fault: Fault) -> str:
        if fault.family == TYPE:
            return self._of_parameter(fault)
        return self._of_result(fault) if fault.family == JUSTIFIED else self._of_comparison(fault)

    def _listing(self, name: str) -> Listing:
        place = self.planter.tree.places[name]
        known = self.planter.listings.get(place)
        return known or self.images.listings([self.planter.game.functions(place[0])[place[1]]])[place]

    @staticmethod
    def _shown(listing: Listing, places: set[int]) -> str:
        return _joined({at: " ".join(listing.lines[at].text.split()) for at in places})

    def _of_result(self, fault: Fault) -> str:
        listing = self._listing(fault.function)
        returns = [at for at in listing.reached - listing.tables.keys() if listing.lines[at].leaves and listing.lines[at].target is None]
        places = self._shown(listing, set().union(*(filled_at(listing, at, "r0") for at in returns)))
        return f"the result of {fault.function} is filled at {places}" if places else self._whole(fault.function, listing)

    def _of_parameter(self, fault: Fault) -> str:
        found = RANK.match(fault.told)
        rank, target = int(found[1]) if found else REGISTERS, self.planter.tree.places[fault.function]
        told = list(self._passed(fault, target, rank))
        listing = self._listing(fault.function)
        used = used_at(listing, f"r{rank}") if rank < REGISTERS else None
        told += [f"{fault.function} uses r{rank} at {self._shown(listing, {used})}"] if used is not None else []
        return "; ".join(told) or self._whole(fault.function, listing)

    def _passed(self, fault: Fault, target: Place, rank: int) -> Iterator[str]:
        for name in fault.touched:
            listing = self._listing(name)
            calls = [at for at in sorted(listing.reached) if listing.lines[at].is_call and listing.lines[at].target == target[1]]
            if calls and rank < REGISTERS:
                filled = self._shown(listing, set().union(*(filled_at(listing, at, f"r{rank}") for at in calls)))
                yield f"{name} fills r{rank} at {filled or 'its entry'} for the call at {', '.join(f'{at:#010x}' for at in calls)}"
            elif calls:
                yield f"{name} passes it on the stack for the call at {', '.join(f'{at:#010x}' for at in calls)}"

    def _of_comparison(self, fault: Fault) -> str:
        listing, edit = self._listing(fault.function), fault.edits[0]
        read = CONSTANT.match(self.planter.text(edit.path), edit.start) if fault.family == ORDER else None
        number = edit.old if fault.family != ORDER else read["number"] if read is not None else None
        places = _joined(self._compared(listing, number))
        what = f"a value with {number}" if number is not None else "two registers"
        return f"{fault.function} compares {what} at {places}" if places else self._whole(fault.function, listing)

    def _compared(self, listing: Listing, number: str | None) -> dict[int, str]:
        found = [(at, COMPARED.match(listing.lines[at].text)) for at in sorted(listing.reached)]
        texts = {at: (read, " ".join(read[0].split())) for at, read in found if read is not None}
        if number is None:
            return {at: text for at, (read, text) in texts.items() if read["other"]}
        value, near = int(number, 0), {at: (int(read["value"]), text) for at, (read, text) in texts.items() if read["value"]}
        exact = {at: text for at, (compared, text) in near.items() if compared == value}
        for each in self.planter.game.flow(listing.function.place)["jumps"]:
            at, rank = int(each["address"], 16), value - each["lowest"]
            if 0 <= rank < each["cases"]:
                exact[at] = f"case {number} goes to {listing.tables[at][rank]:#010x}"
        return exact or {at: text for at, (compared, text) in near.items() if abs(compared - value) == 1}

    @staticmethod
    def _whole(name: str, listing: Listing) -> str:
        return f"no single line of {name} tells it, read from {listing.function.address:#010x} to {listing.function.end:#010x}"
