from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from bench.elf import Elf, read_elf
from bench.errors import Refused, Unrun
from bench.files import read_bytes, write_whole

LARGEST_SOURCE = 4 << 20
LARGEST_OBJECT = 16 << 20
MOST_SOURCES = 20_000
OUTSIDE = frozenset(("build", "code", "scripts", "site"))
WORKSHOP = Path("build/proof")
TYPES = "-gdwarf-5"
SECONDS = 240
STOPPED = "Killed signal terminated program"
BLAMED = re.compile(r"^\S.*?:\d+:(?:\d+:)? [Ee]rror: ", re.MULTILINE)
HEAD, AT_LINE, AT = re.compile(r"([0-9a-f]+) <([^>]+)>:$"), re.compile(r"(\S.*):(\d+)(?: \(discriminator \d+\))?$"), re.compile(r"\s+([0-9a-f]+):\t")

type Line = tuple[str, int]


@dataclass(frozen=True)
class Built:
    source: Path
    elf: Elf
    expand: Callable[[], str]


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _lines_in(listing: str, known: Collection[str]) -> Iterator[tuple[tuple[str, int], Line]]:
    name, start, line = "", 0, ("", 0)
    for each in listing.splitlines():
        if (head := HEAD.match(each)) is not None:
            start, name, line = int(head[1], 16), head[2], ("", 0)
        elif (at := AT_LINE.match(each)) is not None:
            path = next((path for path in sorted(known, key=len, reverse=True) if at[1] == path or at[1].endswith(f"/{path}")), "")
            line = path, int(at[2])
        elif (found := AT.match(each)) is not None:
            yield (name, int(found[1], 16) - start), line


def _launch(command: Sequence[str], folder: Path) -> subprocess.CompletedProcess[str]:
    try:
        made = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=SECONDS, check=False, env=os.environ | {"LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unrun(f"{command[0]} cannot be run: {error}") from error
    if made.returncode < 0 or STOPPED in made.stderr:
        raise Unrun(f"{command[0]} is stopped from outside before its end")
    return made


def _blames(compiler: str, source: Path, kind: str, told: str) -> Refused:
    if BLAMED.search(told) is None:
        raise Unrun(f"{compiler} fails on {source} and names no line of it: {told.strip()[-400:]}")
    return Refused(source, 0, f"does not {kind}:\n{told[:4000]}")


class Tree:
    def __init__(self, root: Path, compiler: str) -> None:
        if not (root / "rom/eur").is_dir():
            raise Refused(root, 0, "not a tree of the game, rom/eur is missing")
        self.root, self.compiler = root.resolve(), compiler
        made = _launch(["make", "--silent", "--no-print-directory", "flags"], self.root)
        if made.returncode or not made.stdout.strip():
            raise Refused(self.root / "Makefile", 0, f"make flags fails: {made.stderr.strip()[-400:]}")
        self.flags = shlex.split(made.stdout)
        named = _launch([compiler, "--version"], self.root)
        self.options = _digest(json.dumps([named.stdout.splitlines()[:1], self.flags]).encode())

    @property
    def workshop(self) -> Path:
        return self.root / WORKSHOP

    def fingerprints(self) -> dict[str, dict[str, str]]:
        made = _launch(["make", "--silent", "--no-print-directory", "fingerprints"], self.root)
        path = self.root / "Makefile"
        if made.returncode:
            raise Refused(path, 0, f"make fingerprints fails: {made.stderr.strip()[-400:]}")
        try:
            rows = json.loads(made.stdout)["functions"]
            return {row["name"]: {kind: str(row[kind]) for kind in ("object", "interface")} for row in rows}
        except (ValueError, KeyError, TypeError) as error:
            raise Refused(path, 0, f"make fingerprints prints no object and interface in JSON: {error!r}") from error

    def sources(self) -> list[Path]:
        found = []
        for folder, names, files in os.walk(self.root):
            at_root = Path(folder) == self.root
            names[:] = sorted(name for name in names if not name.startswith(".") and not (at_root and name in OUTSIDE))
            found += [Path(folder, name).relative_to(self.root) for name in files if name.endswith(".c")]
        if len(found) > MOST_SOURCES:
            raise Refused(self.root, 0, f"more than {MOST_SOURCES} sources")
        return sorted(found)

    def built(self) -> Iterator[Built]:
        for source in self.sources():
            yield Built(source, self._kept(source), functools.partial(self.expanded, source))

    def _kept(self, source: Path) -> Elf:
        place = self.workshop / "objects" / source.with_suffix(".object")
        ledger = place.with_suffix(".json")
        if not place.is_file() or not self._is_fresh(ledger):
            content, needs = self.compile(source)
            write_whole(place, content)
            seen = {name: _digest(read_bytes(self.root / name, LARGEST_SOURCE)) for name in needs}
            write_whole(ledger, json.dumps({"options": self.options, "object": _digest(content), "needs": seen}).encode())
        content = read_bytes(place, LARGEST_OBJECT)
        if json.loads(ledger.read_bytes())["object"] != _digest(content):
            raise Refused(place, 0, "changed since it was compiled, remove build/proof")
        return read_elf(str(source), content)

    def _is_fresh(self, ledger: Path) -> bool:
        try:
            kept = json.loads(ledger.read_bytes())
            if kept["options"] != self.options or not kept["needs"]:
                return False
            return all(_digest((self.root / name).read_bytes()) == digest for name, digest in kept["needs"].items())
        except (OSError, KeyError, ValueError):
            return False

    def needs(self, source: Path) -> list[Path]:
        ledger = (self.workshop / "objects" / source).with_suffix(".json")
        return [Path(name) for name in json.loads(ledger.read_bytes())["needs"]]

    def compile(self, source: Path, extra: Sequence[str] = (), at: Path | None = None) -> tuple[bytes, list[str]]:
        with tempfile.TemporaryDirectory(prefix="proof-") as name:
            folder = Path(name)
            command = [self.compiler, *self.flags, *extra, TYPES]
            command += ["-MD", "-MF", str(folder / "needs"), "-MT", "object", "-c", str(source), "-o", str(folder / "object")]
            made = _launch(command, at or self.root)
            if made.returncode:
                raise _blames(self.compiler, source, "compile", made.stderr)
            needs = (folder / "needs").read_text(encoding="utf-8").replace("\\\n", " ").split()[1:]
            return (folder / "object").read_bytes(), needs

    def expanded(self, source: Path, at: Path | None = None) -> str:
        made = _launch([self.compiler, *self.flags, "-w", "-E", "-P", str(source)], at or self.root)
        if made.returncode:
            raise _blames(self.compiler, source, "expand", made.stderr)
        return made.stdout

    def compile_changed(self, source: Path, texts: Mapping[Path, str], extra: Sequence[str] = (), is_played: bool = True) -> tuple[bytes, str]:
        with tempfile.TemporaryDirectory(prefix="proof-") as name:
            copy = Path(name)
            for each in {source, *texts, *self.needs(source)}:
                if each.is_absolute() or ".." in each.parts:
                    raise Refused(source, 0, f"{each} is outside the tree")
                content = texts[each].encode() if each in texts else read_bytes(self.root / each, LARGEST_SOURCE)
                write_whole(copy / each, content)
            return self.compile(source, extra, copy)[0], self.expanded(source, copy) if is_played else ""

    def lines(self, content: bytes, source: Path) -> dict[tuple[str, int], Line]:
        known = {str(each) for each in (source, *self.needs(source))}
        with tempfile.TemporaryDirectory(prefix="proof-") as name:
            place = Path(name, "object")
            place.write_bytes(content)
            reader = _launch([self.compiler, "-print-prog-name=objdump"], self.root).stdout.strip()
            made = _launch([reader, "--disassemble", "--line-numbers", "--no-show-raw-insn", str(place)], self.root)
        if made.returncode:
            raise Refused(source, 0, f"its lines cannot be read: {made.stderr[:400]}")
        return dict(_lines_in(made.stdout, known))
