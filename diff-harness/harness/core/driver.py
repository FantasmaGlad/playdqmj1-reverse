from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

BATCH_BYTES = 4096
ANSWER_SECONDS = 60.0
CHECKS_PER_WAIT = 20


class DriverFault(Exception):
    pass


def parse_fields(reply: str) -> dict[str, str]:
    pairs = [word.partition("=") for word in reply.split()]
    if not all(separator for _, separator, _ in pairs):
        raise DriverFault(f"the core driver gave a malformed reply: {reply[:200]}")
    return {name: value for name, _, value in pairs}


class _Watchdog:
    def __init__(self, process: subprocess.Popen, seconds: float):
        self._process, self._seconds = process, seconds
        self._asked: float | None = None
        self._closed = threading.Event()
        self.expired = False
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def __enter__(self) -> None:
        self._asked = time.monotonic()

    def __exit__(self, *_exception) -> None:
        self._asked = None

    def close(self) -> None:
        self._closed.set()
        self._thread.join()

    def _watch(self) -> None:
        while not self._closed.wait(self._seconds / CHECKS_PER_WAIT):
            asked = self._asked
            if asked is not None and time.monotonic() - asked > self._seconds:
                self.expired = True
                self._process.kill()
                return


class Driver:
    def __init__(self, command: tuple[str, ...], seconds: float = ANSWER_SECONDS):
        self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._watchdog, self._seconds = _Watchdog(self._process, seconds), seconds

    @classmethod
    def for_rom(cls, binary: Path, rom: Path) -> Driver:
        return cls((str(binary), "drive", str(rom)))

    def close(self) -> None:
        self._watchdog.close()
        self._process.stdout.close()
        try:
            self._process.stdin.close()
        except BrokenPipeError:
            self._process.kill()
        self._process.wait()

    def ask(self, request: str) -> str:
        return self.ask_all((request,))[0]

    def ask_all(self, requests: Iterable[str]) -> list[str]:
        return [reply for batch in _batches(requests) for reply in self._exchange(batch)]

    def fields(self, request: str) -> dict[str, str]:
        return parse_fields(self.ask(request))

    def section(self, name: str) -> bytes:
        return bytes.fromhex(self.ask(f"section {name}"))

    def replace_table(self, name: str, table: bytes) -> None:
        self.ask(f"table {name} {table.hex()}")

    def _exchange(self, requests: list[str]) -> list[str]:
        with self._watchdog:
            self._send("".join(f"{request}\n" for request in requests))
            replies = [self._receive(request) for request in requests]
        for request, reply in zip(requests, replies, strict=True):
            if reply.startswith("error: "):
                raise DriverFault(f"{reply[7:]}, on: {request[:200]}")
        return replies

    def _send(self, text: str) -> None:
        try:
            self._process.stdin.write(text.encode("ascii"))
            self._process.stdin.flush()
        except OSError as error:
            raise DriverFault(f"the core driver stopped: {error}") from error

    def _receive(self, request: str) -> str:
        reply = self._process.stdout.readline().decode("ascii")
        if reply.endswith("\n"):
            return reply[:-1]
        cause = f"gave no answer in {self._seconds:g} s" if self._watchdog.expired else "stopped"
        raise DriverFault(f"the core driver {cause} on: {request[:200]}")


def _batches(requests: Iterable[str]) -> Iterator[list[str]]:
    batch, size = [], 0
    for request in requests:
        length = len(request) + 1
        if batch and size + length > BATCH_BYTES:
            yield batch
            batch, size = [], 0
        batch.append(request)
        size += length
    if batch:
        yield batch
