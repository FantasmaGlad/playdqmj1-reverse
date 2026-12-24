from __future__ import annotations

import contextlib
import io
import json
import os
import sys
from pathlib import Path
from unittest import mock

from player import cli
from tests import fabric
from tests.test_documents import Bench

FAKE = Path(__file__).with_name("fake_driver.py")


class PlayedWorkbench(fabric.Workbench):
    def __init__(self, directory: Path) -> None:
        super().__init__(directory)
        self.starts = directory / "starts"
        self.starts.mkdir()
        (self.starts / "one.mln").write_bytes(fabric.state())
        (self.starts / "one.sav").write_bytes(b"s" * 512)
        self.driver = directory / "driver"
        self.fault()

    def fault(self, kind: str = "none", frame: int = 0, wait: int = 0) -> None:
        settings = {"kind": kind, "frame": frame, "wait": wait}
        (self.directory / "fault.json").write_text(json.dumps(settings))
        (self.directory / "second").unlink(missing_ok=True)
        (self.directory / "orders").unlink(missing_ok=True)
        words = sys.executable, "-I", FAKE, self.directory
        self.driver.write_text("#!/bin/sh\nexec " + " ".join(f"'{one}'" for one in words) + "\n")
        self.driver.chmod(0o755)

    def orders(self) -> list[str]:
        return (self.directory / "orders").read_text().splitlines()

    def environment(self) -> dict[str, str]:
        return {
            "PLAYDQMJ1_ROM_EUR": str(self.rom), "PLAYDQMJ1_SCENE_DRIVER": str(self.driver),
            "PLAYDQMJ1_SCENE_STARTS": str(self.starts),
            "PLAYDQMJ1_STATES": str(self.directory / "states"),
        }


class PlayBench(Bench):
    workbench = PlayedWorkbench

    def run_cli(self, *arguments, patience="0.05"):
        out, errors = io.StringIO(), io.StringIO()
        timed = () if arguments[0] == "check" else ("--patience", patience)
        with (
            mock.patch.dict(os.environ, self.bench.environment()),
            mock.patch.object(cli, "MAP", self.bench.map),
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors),
        ):
            code = cli.main([str(one) for one in (*arguments, *timed)])
        return code, out.getvalue(), errors.getvalue()

    def settled(self, document=None):
        fault = json.loads((self.bench.directory / "fault.json").read_text())
        self.bench.fault()
        path = self.bench.store(document or fabric.scene())
        status, out, errors = self.run_cli("record", path, "--json")
        if status == 0:
            document = json.loads(path.read_text())
            document["expected"] = [one["expected"] for one in json.loads(out)["checkpoints"]]
            path.write_text(json.dumps(document))
        self.bench.fault(**fault)
        return path

    def compare(self, code=fabric.GOOD_CODE, document=None, **listing):
        path = self.settled(document)
        built = self.bench.build(code, listing)
        status, out, errors = self.run_cli("compare", path, "--built", built, "--json")
        return status, json.loads(out) if out else {}, errors

    def found(self, told):
        return [one["what"] for one in told["divergences"][0]["findings"]]
