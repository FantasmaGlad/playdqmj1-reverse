from __future__ import annotations

import subprocess
from collections.abc import Iterable, Iterator
from pathlib import Path

BATCH_BYTES = 4096


class DriverFault(Exception):
    pass


def parse_fields(reply: str) -> dict[str, str]:
    return dict(word.split("=", 1) for word in reply.split())


class Driver:
    def __init__(self, command: tuple[str, ...]):
        self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    @classmethod
    def for_rom(cls, binary: Path, rom: Path) -> Driver:
        return cls((str(binary), "drive", str(rom)))

    def close(self) -> None:
        self._process.stdin.close()
        self._process.stdout.close()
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

    def _exchange(self, requests: list[str]) -> Iterator[str]:
        text = "".join(f"{request}\n" for request in requests)
        try:
            self._process.stdin.write(text.encode("ascii"))
            self._process.stdin.flush()
        except OSError as error:
            raise DriverFault(f"the core driver stopped: {error}") from error
        for request in requests:
            reply = self._process.stdout.readline().decode("ascii")
            if not reply.endswith("\n"):
                raise DriverFault(f"the core driver stopped on: {request[:200]}")
            if reply.startswith("error: "):
                raise DriverFault(f"{reply[7:-1]}, on: {request[:200]}")
            yield reply[:-1]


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
