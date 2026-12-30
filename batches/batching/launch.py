from __future__ import annotations

import os
import signal
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from batching.errors import Late, Refused

LARGEST_OUTPUT = 256 << 20
SECONDS = 235


@dataclass(frozen=True)
class Outcome:
    code: int
    output: str
    errors: str


def _finish(process: subprocess.Popen[bytes], seconds: float) -> int:
    try:
        return process.wait(seconds)
    except BaseException:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        raise


@contextmanager
def bounded(seconds: float, place: Path) -> Iterator[None]:
    def stop(*_: object) -> None:
        raise Late(place)

    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def launch(command: Sequence[str], folder: Path | None = None, seconds: float = SECONDS) -> Outcome:
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(
                command, cwd=folder, stdin=subprocess.DEVNULL, stdout=output, stderr=errors, start_new_session=True
            )
            code = _finish(process, seconds)
        except subprocess.TimeoutExpired as error:
            raise Late(command[0], f"stopped after {seconds:.0f} seconds") from error
        except OSError as error:
            raise Refused(command[0], 0, f"cannot be run: {error.strerror}") from error
        texts = []
        for stream in (output, errors):
            if stream.seek(0, 2) > LARGEST_OUTPUT:
                raise Refused(command[0], 0, f"printed more than {LARGEST_OUTPUT} bytes")
            stream.seek(0)
            texts.append(stream.read().decode("utf-8", "replace"))
    return Outcome(code, *texts)


def output_of(command: Sequence[str], folder: Path | None = None) -> str:
    made = launch(command, folder)
    if made.code:
        raise Refused(command[0], 0, f"exit status {made.code}: {made.errors.strip()[-2000:]}")
    return made.output
