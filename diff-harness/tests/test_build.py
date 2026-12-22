import contextlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness import cli
from harness.core import build
from harness.errors import Unavailable
from tests.test_cli import quietly


def artifact(name, folder, **more):
    return {
        "reason": "compiler-artifact", "target": {"name": name},
        "manifest_path": str(folder / "Cargo.toml"), "executable": None, **more,
    }


def artifacts(root, driver="/built/release/dqmj1-inspect"):
    crates = [artifact(f"playdqmj1_{name}", root / "crates" / name) for name in build.CORE_CRATES]
    program = artifact(build.PACKAGE, build.REPOSITORY, executable=str(driver))
    return [*crates, artifact("sha2", Path("/registry/sha2")), program]


class FakeCargo:
    def __init__(self, pinned, ignores_the_patch=False):
        self.pinned, self.ignores_the_patch = pinned, ignores_the_patch

    def __call__(self, *arguments, directory):
        root = self.pinned
        (directory / build.LOCK_FILE).write_text("rewritten by cargo", encoding="ascii")
        if "--config" in arguments and not self.ignores_the_patch:
            patch = arguments[arguments.index("--config") + 1]
            root = Path(json.loads(patch.split("path=")[1])).parents[1]
        messages = *artifacts(root, self.link(arguments, root)), {"reason": "build-finished"}
        return "\n".join(map(json.dumps, messages))


    @staticmethod
    def link(arguments, root):
        (target,) = (one.partition("=")[2] for one in arguments if one.startswith("--target-dir="))
        driver = Path(target, "release", build.PACKAGE)
        driver.parent.mkdir(parents=True, exist_ok=True)
        driver.write_text(root.name, encoding="ascii")
        return driver


class CoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.pinned, self.other = self.core("pinned"), self.core("other")

    def core(self, name):
        root = self.folder / name
        record = root / "crates" / "sim" / build.RECORDED_BATTLES
        record.parent.mkdir(parents=True)
        record.write_text(name, encoding="ascii")
        return root

    @contextlib.contextmanager
    def prepared(self, wanted, **habits):
        with (
            mock.patch.object(build, "_cargo", FakeCargo(self.pinned, **habits)),
            mock.patch.object(build, "_scenes", return_value="scenes"),
            build.prepare(wanted) as built,
        ):
            yield built

    def prepare(self, wanted, **habits):
        with self.prepared(wanted, **habits) as built:
            return built

    def test_a_second_run_does_not_replace_the_driver_of_the_first(self):
        with self.prepared(self.other) as first, self.prepared(None) as second:
            drivers = [built.driver.read_text(encoding="ascii") for built in (first, second)]
        self.assertEqual(drivers, ["other", "pinned"])
        self.assertFalse(first.driver.exists() or second.driver.exists())

    def test_cargo_never_writes_in_the_repository(self):
        lock = build.REPOSITORY / build.LOCK_FILE
        before = lock.read_bytes()
        with self.prepared(self.other):
            self.assertEqual(lock.read_bytes(), before)

    def test_the_core_that_was_compiled_is_the_one_named(self):
        self.assertEqual(self.prepare(None).core.root, self.pinned)
        built = self.prepare(self.other)
        self.assertEqual((built.core.root, built.recorded_battles), (self.other, "other"))

    def test_a_core_left_aside_by_cargo_is_refused(self):
        with self.assertRaises(Unavailable) as refusal:
            self.prepare(self.other, ignores_the_patch=True)
        self.assertIn(f"cargo took {self.pinned} instead", str(refusal.exception))

    def test_a_core_left_aside_by_cargo_exits_with_two(self):
        with (
            mock.patch.object(cli, "identify"),
            mock.patch.object(build, "_cargo", FakeCargo(self.pinned, ignores_the_patch=True)),
        ):
            code, output, errors = quietly(cli.main, ["a.nds", "--core", str(self.other)])
        self.assertEqual(code, cli.UNAVAILABLE)
        self.assertIn("was not compiled", errors)
        self.assertNotIn("conforms", output)

    def test_a_partial_or_mixed_core_is_refused(self):
        whole = artifacts(self.pinned)
        for built in (whole[1:], [*artifacts(self.other)[:1], *whole[1:]], []):
            with self.assertRaisesRegex(Unavailable, "did not build one whole core"):
                build.compiled_root(built, None)

    def git(self, *arguments):
        identity = ("-c", "user.name=a", "-c", "user.email=a@b.c", "-c", "commit.gpgsign=false")
        command = ("git", "-C", str(self.pinned), *identity, *arguments)
        subprocess.run(command, check=True, capture_output=True)

    def test_the_revision_tells_a_modified_and_an_unversioned_core(self):
        self.assertIn("not a git checkout", build.revision_of(self.pinned))
        self.git("init")
        self.git("add", ".")
        self.git("commit", "-m", "first")
        self.assertRegex(build.revision_of(self.pinned), "^[0-9a-f]{40}$")
        self.assertIn("not a git checkout", build.revision_of(self.pinned / "crates"))
        (self.pinned / "crates" / "new.rs").write_text("")
        self.assertRegex(build.revision_of(self.pinned), "^[0-9a-f]{40}-modified$")
