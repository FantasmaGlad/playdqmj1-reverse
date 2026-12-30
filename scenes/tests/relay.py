from __future__ import annotations

import subprocess
import sys
from pathlib import Path

MAIN_WORD, MAIN_READ = 0x300000, 1 << 20


def losing(reply: str) -> str:
    head, last = reply.rsplit(" ", 1)
    if "=" in last:
        return reply
    frame, wanted, elapsed, rest = last.split(":", 3)
    return f"{head} {frame}:{wanted}:{int(elapsed) + 1}:{rest}"


def altered(kind: str, order: str, reply: str) -> str:
    if kind == "picture" and order == "picture":
        return reply[:-1] + ("0" if reply[-1] != "0" else "1")
    if kind == "memory" and order == f"read rest-main {MAIN_WORD:x} {MAIN_READ}":
        return reply[:-1] + ("0" if reply[-1] != "0" else "1")
    if kind == "mute" and order.startswith("read itcm") and order.endswith(" 4"):
        return "OK 00000000"
    if kind == "lost" and order == "turns":
        return losing(reply)
    return reply


def main() -> int:
    driver, kind, after, marker = sys.argv[1], sys.argv[2], int(sys.argv[3]), Path(sys.argv[4])
    second = marker.exists()
    marker.touch()
    pictures = 0
    pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "text": True}
    with subprocess.Popen([driver], **pipes) as inner:
        print(inner.stdout.readline(), end="", flush=True)
        for line in sys.stdin:
            pictures += line == "picture\n"
            faulty = second and pictures >= after
            if faulty and kind == "crash":
                inner.kill()
                return 3
            inner.stdin.write(line)
            inner.stdin.flush()
            reply = inner.stdout.readline().rstrip("\n")
            print(altered(kind, line.rstrip("\n"), reply) if faulty else reply, flush=True)
            if line == "quit\n":
                break
        return inner.wait()


if __name__ == "__main__":
    sys.exit(main())
