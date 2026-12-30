from __future__ import annotations

import os
import re
import selectors
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from player.errors import EmulatorFault
from player.pace import Turn, Unended
from player.scene import KEYS

PROTOCOL = 3
READY = f"READY protocol={PROTOCOL}"
SECONDS_TO_START = 30.0
SECONDS_PER_ORDER = 30.0
FRAMES_PER_SECOND_AT_WORST = 10
SECONDS_TO_LEAVE = 10.0
LONGEST_REPLY = 3 << 20
LONGEST_READ = 1 << 20
LONGEST_WRITE = 16 << 10
SHOWN_ERRORS = 500
HELD = re.compile(r"(rest|point)=(?:none|(\d{1,10}):([0-9a-f]{8}):([0-9a-f]{8}))")
NUMBER = r"\d{1,16}"
TURNS = re.compile(
    rf"count=({NUMBER}) dropped=({NUMBER}) open=({NUMBER}(?::{NUMBER}){{2}})"
    rf"((?: {NUMBER}(?::{NUMBER}){{4}})*)"
)
PICTURE_BYTES = 256 * 384 * 3


def key_mask(pressed: Sequence[str]) -> int:
    return sum(1 << KEYS.index(key) for key in pressed)


@dataclass(frozen=True)
class Held:
    frame: int
    stack: int
    interrupts: int


class Emulator:
    def __init__(self, program: Path, name: str, patience: float = 1.0) -> None:
        self.name = name
        self._patience = patience
        self._pending = bytearray()
        self._deadline = 0.0
        self.frame = 0
        self._errors = tempfile.TemporaryFile()
        try:
            self._process = subprocess.Popen(
                [str(program)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=self._errors, bufsize=0,
            )
        except OSError as error:
            self._errors.close()
            raise EmulatorFault(f"{name}: the emulator does not start: {error}") from error
        self._selector = selectors.DefaultSelector()
        self._selector.register(self._process.stdout, selectors.EVENT_READ)
        try:
            self._expect_ready()
        except BaseException:
            self.kill()
            raise

    def _expect_ready(self) -> None:
        self._deadline = time.monotonic() + SECONDS_TO_START * self._patience
        greeting = self._line("start")
        if greeting != READY:
            raise self._fault("start", f"expected {READY!r}, the emulator says {greeting[:80]!r}")

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type | None, *_rest: object) -> None:
        if kind is None:
            self.leave()
        else:
            self.kill()

    def _fault(self, order: str, reason: str) -> EmulatorFault:
        self._errors.seek(max(self._errors.seek(0, os.SEEK_END) - SHOWN_ERRORS, 0))
        told = self._errors.read().decode("utf-8", "replace").strip()
        return EmulatorFault(f"{self.name}: {order[:60]}: {reason}{f' ({told})' if told else ''}")

    def _parting(self) -> str:
        try:
            status = self._process.wait(SECONDS_TO_LEAVE * self._patience)
            return f"the emulator left, status {status}"
        except subprocess.TimeoutExpired:
            return "the emulator closed its output and does not leave"

    def _line(self, order: str) -> str:
        while (end := self._pending.find(b"\n")) < 0:
            if len(self._pending) > LONGEST_REPLY:
                raise self._fault(order, "endless reply")
            left = self._deadline - time.monotonic()
            if left <= 0 or not self._selector.select(left):
                raise self._fault(order, "no reply in time")
            received = os.read(self._process.stdout.fileno(), 1 << 20)
            if not received:
                raise self._fault(order, self._parting())
            self._pending += received
        line = bytes(self._pending[:end])
        del self._pending[:end + 1]
        try:
            return line.decode("ascii")
        except UnicodeDecodeError as error:
            raise self._fault(order, "reply out of ASCII") from error

    def send(self, order: str, seconds: float = SECONDS_PER_ORDER) -> None:
        if self._pending:
            raise self._fault(order, "a reply nobody asked for")
        self._deadline = time.monotonic() + seconds * self._patience
        try:
            self._process.stdin.write(order.encode() + b"\n")
        except OSError as error:
            raise self._fault(order, f"the emulator does not listen: {error}") from error

    def receive(self, order: str) -> str:
        reply = self._line(order)
        if reply == "OK":
            return ""
        if not reply.startswith("OK "):
            raise self._fault(order, reply[:200] or "empty reply")
        return reply.removeprefix("OK ")

    def ask(self, order: str, seconds: float = SECONDS_PER_ORDER) -> str:
        self.send(order, seconds)
        return self.receive(order)

    def send_step(self, frames: int) -> None:
        self.send(f"step {frames}", SECONDS_PER_ORDER + frames / FRAMES_PER_SECOND_AT_WORST)

    def receive_step(self, frames: int) -> int:
        reached = self._field(self.receive("step"), "frame")
        if reached != self.frame + frames:
            asked = f"frame {self.frame} and {frames} more"
            raise self._fault("step", f"{asked} asked, the emulator is at frame {reached}")
        self.frame = reached
        return reached

    def start_counting(self) -> None:
        self.frame = self._field(self.ask("info"), "frame")

    def held(self, since: int, order: str = "held") -> dict[str, Held]:
        parts = [HELD.fullmatch(part) for part in self.ask(order).split(" ")]
        if len(parts) != 2 or not all(parts):
            raise self._fault(order, "unreadable reply")
        found = {
            one[1]: Held(int(one[2]), int(one[3], 16), int(one[4], 16)) for one in parts if one[2]
        }
        for one in found.values():
            if not since <= one.frame <= self.frame:
                told = f"an instant at frame {one.frame}, out of {since} to {self.frame}"
                raise self._fault(order, told)
        return found

    def turns(self, since: int) -> tuple[list[Turn], Unended]:
        found = TURNS.fullmatch(self.ask("turns"))
        if not found:
            raise self._fault("turns", "unreadable reply")
        count, dropped, unended, told = found.groups()
        turns = [Turn(*map(int, one.split(":"))) for one in told.split()]
        if int(dropped) or int(count) != len(turns):
            raise self._fault("turns", f"{count} turns, {dropped} dropped, {len(turns)} told")
        last = Unended(*map(int, unended.split(":")))
        frames = [since, *(one.frame for one in turns), self.frame]
        if frames != sorted(frames) or last.frame != self.frame:
            raise self._fault("turns", f"a turn out of the frames {since} to {self.frame}")
        for one in (*turns, last):
            if one.elapsed > one.frame:
                told = f"{one.elapsed} refreshes counted since the last turn"
                raise self._fault("turns", f"{told}, the console has drawn {one.frame} pictures")
        return turns, last

    def _field(self, reply: str, name: str) -> int:
        found = re.search(rf"(?:^| ){name}=(\d{{1,16}})(?: |$)", reply)
        if not found:
            raise self._fault(name, f"reply without {name}")
        return int(found[1])

    def save_length(self) -> int:
        return self._field(self.ask("info"), "save")

    def _bytes(self, order: str, count: int) -> bytes:
        reply = self.ask(order)
        try:
            data = bytes.fromhex(reply)
        except ValueError as error:
            raise self._fault(order, "reply out of hexadecimal") from error
        if len(data) != count:
            raise self._fault(order, f"expected {count} bytes, {len(data)} came")
        return data

    def picture(self) -> bytes:
        return self._bytes("picture", PICTURE_BYTES)

    def read(self, region: str, offset: int, count: int) -> bytes:
        parts = []
        for at in range(offset, offset + count, LONGEST_READ):
            size = min(LONGEST_READ, offset + count - at)
            parts.append(self._bytes(f"read {region} {at:x} {size}", size))
        return b"".join(parts)

    def give_file(self, order: str, path: Path) -> None:
        if "\n" in str(path):
            raise self._fault(order, "a path cannot hold a line break")
        self.ask(f"{order} {path}")

    def _in_pieces(self, order: str, offset: int, data: bytes) -> None:
        for at in range(0, len(data), LONGEST_WRITE):
            piece = data[at:at + LONGEST_WRITE]
            stored = self._field(self.ask(f"{order} {offset + at:x} {piece.hex()}"), "bytes")
            if stored != len(piece):
                raise self._fault(order, f"{stored} bytes stored of {len(piece)}")

    def patch(self, offset: int, data: bytes) -> None:
        self._in_pieces("patch", offset, data)

    def write(self, region: str, offset: int, data: bytes) -> None:
        self._in_pieces(f"write {region}", offset, data)
        if self.read(region, offset, len(data)) != data:
            raise self._fault(f"write {region} {offset:x}", "the memory does not hold it")

    def leave(self) -> None:
        try:
            self.send("quit", SECONDS_TO_LEAVE)
            farewell = self._line("quit")
            status = self._process.wait(SECONDS_TO_LEAVE * self._patience)
            if farewell != "BYE" or status:
                raise self._fault("quit", f"{farewell[:80]!r}, status {status}")
        except subprocess.TimeoutExpired as error:
            raise self._fault("quit", "the emulator does not leave") from error
        finally:
            self.kill()

    def kill(self) -> None:
        if self._process.poll() is None:
            self._process.kill()
        self._process.wait()
        self._selector.close()
        self._process.stdin.close()
        self._process.stdout.close()
        self._errors.close()
