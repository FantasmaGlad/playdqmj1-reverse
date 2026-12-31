from __future__ import annotations

import functools
import hashlib
import json
import os
import shlex
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from bench.elf import Elf, read_elf
from bench.errors import Refused
from bench.files import read_bytes, write_whole

LARGEST_SOURCE = 4 << 20
LARGEST_OBJECT = 16 << 20
MOST_SOURCES = 20_000
OUTSIDE = frozenset(("build", "code", "scripts", "site"))
WORKSHOP = Path("build/proof")
TYPES = "-gdwarf-5"
SECONDS = 240


@dataclass(frozen=True)
class Built:
    source: Path
    elf: Elf
    expand: Callable[[], str]


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _launch(command: Sequence[str], folder: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Refused(folder, 0, f"{command[0]} cannot be run: {error}") from error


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
                raise Refused(source, 0, f"does not compile:\n{made.stderr[:4000]}")
            needs = (folder / "needs").read_text(encoding="utf-8").replace("\\\n", " ").split()[1:]
            return (folder / "object").read_bytes(), needs

    def expanded(self, source: Path, at: Path | None = None) -> str:
        made = _launch([self.compiler, *self.flags, "-w", "-E", "-P", str(source)], at or self.root)
        if made.returncode:
            raise Refused(source, 0, f"does not expand:\n{made.stderr[:4000]}")
        return made.stdout

    def compile_changed(self, source: Path, path: Path, text: str, extra: Sequence[str] = ()) -> tuple[bytes, str]:
        with tempfile.TemporaryDirectory(prefix="proof-") as name:
            copy = Path(name)
            for each in {source, path, *self.needs(source)}:
                if each.is_absolute() or ".." in each.parts:
                    raise Refused(source, 0, f"{each} is outside the tree")
                content = text.encode() if each == path else read_bytes(self.root / each, LARGEST_SOURCE)
                write_whole(copy / each, content)
            return self.compile(source, extra, copy)[0], self.expanded(source, copy)
