from __future__ import annotations

import gc
import multiprocessing
import signal
import time
from collections.abc import Callable, Iterable, Iterator
from multiprocessing.connection import Connection, wait

from bench.errors import Refused, Unrun

LATE = "no time left, run the same command again, without --fresh"
STOPPED = "stopped after it started, for want of time: run the same command again, or with a longer --within"
KILLED = "stopped from outside by a signal: run the same command again, with fewer --jobs when the memory ran out"
UNRUN = "a compiler was stopped before its end: run the same command again, with fewer --jobs"
CLOCK, SIGNAL = "clock", "signal"
HALTED = {KILLED: SIGNAL, UNRUN: SIGNAL, STOPPED: CLOCK, LATE: CLOCK}
OUTSIDE = (-signal.SIGKILL, -signal.SIGTERM)


def _serve[Task, Answer](work: Callable[[Task], Answer], task: Task, pipe: Connection) -> None:
    gc.freeze()
    try:
        answer: tuple[bool, Answer | str] = True, work(task)
    except Refused as error:
        answer = False, str(error)
    except Unrun:
        answer = False, UNRUN
    pipe.send(answer)
    pipe.close()


def each_apart[Task, Answer](
    work: Callable[[Task], Answer], tasks: Iterable[Task], jobs: int, seconds: float | None = None
) -> Iterator[tuple[Task, Answer | None, str]]:
    end = None if seconds is None else time.monotonic() + seconds
    context = multiprocessing.get_context("fork")
    waiting = iter(tasks)
    live: dict[Connection, tuple[multiprocessing.process.BaseProcess, Task]] = {}
    try:
        while True:
            for task in waiting:
                if end is not None and time.monotonic() >= end:
                    yield task, None, LATE
                    continue
                ours, theirs = context.Pipe(duplex=False)
                process = context.Process(target=_serve, args=(work, task, theirs), daemon=True)
                process.start()
                theirs.close()
                live[ours] = process, task
                if len(live) >= jobs:
                    break
            if not live:
                return
            left = None if end is None else max(0.0, end - time.monotonic())
            ready = wait(list(live), left)
            if not ready:
                yield from ((task, None, STOPPED) for _, task in live.values())
                yield from ((task, None, LATE) for task in waiting)
                return
            for pipe in ready:
                process, task = live.pop(pipe)
                yield task, *_received(pipe, process)
    finally:
        for process, _ in live.values():
            process.kill()
            process.join()


def _received(pipe: Connection, process: multiprocessing.process.BaseProcess) -> tuple:
    try:
        is_done, answer = pipe.recv()
    except EOFError:
        process.join()
        return None, KILLED if process.exitcode in OUTSIDE else f"the process ended with code {process.exitcode}"
    finally:
        pipe.close()
    process.join()
    return (answer, "") if is_done else (None, str(answer))
