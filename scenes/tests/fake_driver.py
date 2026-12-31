from __future__ import annotations

import json
import os
import struct
import sys
import time
from pathlib import Path

MAIN = 0x02000000
OVERLAY = 0x184B40
FUNCTION, OVERLAY_FUNCTION = 0x100, OVERLAY + 0x1100
RANDOM, SCORE = 0x100000, OVERLAY + 0x1810
FAST_CODE, FAST_CODE_TWO, COUNTER_AT = 0x40, 0x70, 40
TICKS = 0x1F00
SOUND, SOUND_WATCH = 0x788E0, ["020788e0", "608"]
WATCHED_WRITES = (
    "arm9:{0}:02100000:4:{0:08x}:02000100:02000200 arm7:{0}:02100000:2:{0:08x}:037f0100:037f0200"
)


def word(data: bytes, at: int) -> int:
    return struct.unpack_from("<I", data, at)[0]


class Console:
    def __init__(self, directory: Path) -> None:
        self.fault = json.loads((directory / "fault.json").read_text())
        marker = directory / "second"
        self.faulty = marker.exists()
        marker.touch()
        self.rom = bytearray()
        self.regions: dict[str, bytearray] = {}
        self.frame, self.keys, self.touched = 0, 0, 0
        self.watched: list[str] = []
        self.sounded = False
        self.turns, self.elapsed, self.lost, self.paced = [], 0, 0, False
        self.due: dict[str, int] = {}
        self.held: dict[str, tuple[int, dict[str, bytes]]] = {}
        self.orders = (directory / "orders").open("a")
        self.orders.write(f"pid {os.getpid()}\n")

    def broken(self, kind: str) -> bool:
        return self.faulty and self.fault["kind"] == kind and self.frame >= self.fault["frame"]

    def open(self, path: str) -> str:
        self.rom = bytearray(Path(path).read_bytes())
        return "OK size=1"

    def patch(self, offset: str, data: str) -> str:
        at, held = int(offset, 16), bytes.fromhex(data)
        self.rom[at:at + len(held)] = held
        return f"OK bytes={len(held)}"

    def boot(self) -> str:
        at, size = word(self.rom, 0x20), word(self.rom, 0x2C)
        arm9 = self.rom[at:at + size]
        first, _, data = (word(arm9, 0xB68 + 4 * k) - MAIN for k in range(3))
        fast = word(arm9, first + 4)
        main, itcm, dtcm = bytearray(0x400000), bytearray(0x8000), bytearray(0x4000)
        main[:data] = arm9[:data]
        itcm[:fast] = arm9[data:data + fast]
        dtcm[:0x20] = arm9[data + fast:data + fast + 0x20]
        self.regions = {"main": main, "itcm": itcm, "dtcm": dtcm, "save": bytearray(512)}
        self.load_overlay()
        return "OK frame=0"

    def expect(self) -> str:
        self.held = {}
        self.due = {"rest": self.frame}
        if self.fault["kind"] == "spinning":
            self.due = {"point": self.frame + 1}
        if self.fault["kind"] == "settling":
            self.due = {"point": self.frame + 1} | ({"rest": self.frame + 1} if self.faulty else {})
        if self.fault["kind"] == "sound-while-waiting":
            self.due = {"rest": self.frame + 1}
        if self.fault["kind"] == "both":
            self.due = {"point": self.frame, "rest": self.frame + 1}
        if self.fault["kind"] == "restless":
            self.due = {}
        if self.broken("late"):
            self.due = {"rest": self.frame + self.fault["wait"]}
        self.hold()
        return self.told()

    def hold(self) -> None:
        for kind, frame in self.due.items():
            if kind not in self.held and self.frame >= frame:
                memory = {name: bytes(data) for name, data in self.regions.items()}
                self.held[kind] = self.frame, memory

    def told(self) -> str:
        shown = {kind: "none" for kind in ("rest", "point")}
        off = 2 * self.broken("ahead") - 2 * self.broken("behind")
        shown |= {kind: f"{one[0] + off}:02078710:027e3f7c" for kind, one in self.held.items()}
        return "OK " + " ".join(f"{kind}={text}" for kind, text in shown.items())

    def load_overlay(self) -> None:
        start, end = struct.unpack_from("<2I", self.rom, word(self.rom, 0x48) + 8)
        self.regions["main"][OVERLAY:OVERLAY + end - start] = self.rom[start:end]

    def load(self, _path: str) -> str:
        self.frame = 1000
        return "OK frame=1000"

    def call(self, entry: int, code: int) -> int:
        main, itcm = self.regions["main"], self.regions["itcm"]
        if main[entry + 3] != 0xEA:
            return 1
        if not self.broken("mute") and not (self.broken("half-mute") and code == FAST_CODE_TWO):
            struct.pack_into("<I", itcm, code + COUNTER_AT, word(itcm, code + COUNTER_AT) + 1)
        return itcm[code]

    def step(self, count: str) -> str:
        if self.broken("crash"):
            sys.exit(3)
        if self.broken("silence"):
            time.sleep(60)
        if self.broken("endless"):
            return "OK " + "x" * (4 << 20)
        if self.broken("closed"):
            os.close(1)
            time.sleep(60)
        if self.broken("frozen"):
            return f"OK frame={self.frame}"
        main = self.regions["main"]
        for _ in range(int(count)):
            self.frame += 1
            seed = word(main, RANDOM) * 69069 + self.keys + self.touched
            seed += self.call(FUNCTION, FAST_CODE)
            struct.pack_into("<I", main, RANDOM, seed & 0xFFFFFFFF)
            score = word(main, SCORE) + self.call(OVERLAY_FUNCTION, FAST_CODE_TWO)
            struct.pack_into("<I", main, SCORE, score)
            struct.pack_into("<I", main, TICKS, self.frame ^ self.broken("ticks"))
            if self.broken("sound-while-waiting"):
                main[SOUND] = 9
            self.hold()
            self.turn()
        if self.fault["kind"] == "reload" and self.frame >= self.fault["frame"]:
            self.load_overlay()
        if self.broken("memory"):
            main[0x200000] ^= 1
        if self.broken("flag"):
            struct.pack_into("<I", main, 0x7AE48, 0x200)
        if self.sounding():
            main[SOUND] = 9
        if self.broken("module"):
            main[OVERLAY] ^= 1
        if self.broken("graft"):
            main[FUNCTION:FUNCTION + 4] = self.rom_word(FUNCTION)
        return f"OK frame={self.frame + self.broken('frame')}"

    def turn(self) -> None:
        kind, start = self.fault["kind"], self.fault["frame"]
        self.elapsed += not self.broken("stopped")
        if kind == "loopless" or self.broken("hung") or self.broken("stopped"):
            return
        late = {"lost": self.faulty, "both-lose": True, "one-lost": not self.faulty,
                "shifted": True}.get(kind, False)
        due = start + 4 * (kind == "shifted" and self.faulty)
        losing = late and self.frame >= due and not self.lost
        if self.elapsed < 2 + losing - self.broken("hurried"):
            return
        self.lost += losing
        since = 100_000 + 200_000 * self.broken("slow")
        frame = 1001 if self.broken("backward") else self.frame
        wanted, elapsed = 2 + 2 * self.broken("wanting"), self.elapsed
        if self.broken("flooded"):
            elapsed = 0xFFFFFFFF
        self.turns.append(f"{frame}:{wanted}:{elapsed}:{2 * losing}:{since}")
        self.elapsed = 0

    def told_turns(self) -> str:
        turns, self.turns = self.turns, []
        if self.broken("disordered"):
            turns.reverse()
        if not self.paced or self.broken("untold"):
            return "OK count=0"
        dropped, more = int(self.broken("overrun")), int(self.broken("miscounted"))
        frame = self.frame + self.broken("astray")
        head = f"OK count={len(turns) + more} dropped={dropped} open={frame}:2:{self.elapsed}"
        return " ".join([head, *turns])

    def rom_word(self, at: int) -> bytes:
        return bytes(self.rom[word(self.rom, 0x20) + at:][:4])

    def read(self, region: str, offset: str, count: str) -> str:
        at, size = int(offset, 16), int(count)
        kind, _, name = region.rpartition("-")
        data = (self.held[kind][1] if kind else self.regions)[name][at:at + size]
        if self.broken("short"):
            data = data[:-1]
        return "OK " + ("zz" + data.hex()[2:] if self.broken("garbage") else data.hex())

    def write(self, region: str, offset: str, data: str) -> str:
        at, held = int(offset, 16), bytes.fromhex(data)
        if not self.broken("deaf"):
            self.regions[region][at:at + len(held)] = held
        return f"OK bytes={len(held) - self.broken('partial')}"

    def picture(self) -> str:
        shade = self.regions["main"][SCORE]
        pixels = bytearray([shade]) * (256 * 384 * 3)
        if self.broken("picture"):
            pixels[1000] ^= 1
        return "OK " + pixels.hex()

    def writes(self) -> str:
        if self.watched == SOUND_WATCH:
            return self.sound_writes()
        if not self.watched:
            return "OK count=0 dropped=0"
        dropped = int(self.fault["kind"] == "dropped")
        return f"OK count=2 dropped={dropped} " + WATCHED_WRITES.format(self.frame)

    def sounding(self) -> bool:
        kinds = "sound", "sound-by-arm9", "sound-by-dma9", "sound-lost", "sound-once"
        return any(map(self.broken, kinds)) or self.original_sounds()

    def original_sounds(self) -> bool:
        started = self.frame >= self.fault["frame"]
        return self.fault["kind"] == "sound-by-original" and not self.faulty and started

    def sound_writes(self) -> str:
        sources = ["arm7"] + [one for one in ("arm9", "dma9") if self.broken(f"sound-by-{one}")]
        once = self.broken("sound-once") and not self.sounded
        self.sounded = self.sounded or once
        waiting = self.broken("sound-while-waiting")
        sources += ["arm9"] * (once or waiting or self.original_sounds())
        told = [f"{one}:{self.frame}:020788e0:4:00000009:02000100:02000200" for one in sources]
        return " ".join([f"OK count={len(told)} dropped={int(self.broken('sound-lost'))}", *told])

    def answer(self, line: str) -> str:
        order, _, rest = line.partition(" ")
        if order in ("keys", "touch", "release", "patch", "await"):
            print(line[:40], file=self.orders, flush=True)
        if order == "save":
            return "OK size=512"
        if order in ("open", "load-state"):
            return self.open(rest) if order == "open" else self.load(rest)
        words = rest.split()
        if order == "keys":
            self.keys = int(words[0], 16)
            return "OK"
        if order in ("touch", "release"):
            self.touched = sum(map(int, words))
            return "OK"
        if order == "pace":
            self.paced = words == ["0209a348", "0209a754"]
            return "OK"
        if order == "trace":
            self.watched = words
            return "OK"
        if order in ("await", "held") and self.broken("blind"):
            return "OK rest=none"
        if order in ("await", "held"):
            return self.expect() if order == "await" else self.told()
        if order == "info":
            return f"OK frame={self.frame} save=512"
        actions = {"patch": self.patch, "boot": self.boot, "step": self.step, "read": self.read,
                   "write": self.write, "picture": self.picture, "writes": self.writes,
                   "turns": self.told_turns}
        return actions[order](*words)


def main() -> None:
    console = Console(Path(sys.argv[1]))
    if console.fault["kind"] == "protocol":
        print("READY protocol=99", flush=True)
    elif console.fault["kind"] == "stillborn":
        sys.exit("no such library")
    else:
        print("READY protocol=3", flush=True)
    for line in sys.stdin:
        if line == "quit\n":
            print("BYE", flush=True)
            sys.exit(4 if console.broken("farewell") else 0)
        reply = "ERR refused" if console.broken("refusal") else console.answer(line.rstrip("\n"))
        print(reply + ("\nOK" if console.broken("chatter") else ""), flush=True)


main()
