from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.errors import Unavailable

REPOSITORY = Path(__file__).resolve().parents[3]
LOCK_FILE = "Cargo.lock"
BUILD_FILES = ("Cargo.toml", LOCK_FILE, "rust-toolchain.toml")
SOURCES = "crates"
PACKAGE = "dqmj1-inspect"
CORE_SOURCE = "https://github.com/FantasmaGlad/playdqmj1-core"
CORE_CRATES = ("core", "sim", "formats")
RECORDED_BATTLES = Path("tests", "battle", "observed.txt")
EXPORT_SOURCE = Path(__file__).with_name("scene_export.rs")
EXPORT_MANIFEST = """[package]
name = "scene-export"
version = "0.0.0"
edition = "2024"
publish = false

[dependencies]
playdqmj1-sim = {{ path = {sim} }}
playdqmj1-formats = {{ path = {formats} }}

[workspace]
"""


@dataclass(frozen=True)
class CompiledCore:
    root: Path
    revision: str

    def crate(self, name: str) -> Path:
        return self.root / "crates" / name

    def __str__(self) -> str:
        return f"{self.root} revision {self.revision}"


@dataclass(frozen=True)
class CoreBuild:
    core: CompiledCore
    driver: Path
    recorded_battles: str
    scenes: str


def _copied_workspace(folder: Path) -> Path:
    workspace = folder / "workspace"
    shutil.copytree(REPOSITORY / SOURCES, workspace / SOURCES)
    for name in BUILD_FILES:
        shutil.copyfile(REPOSITORY / name, workspace / name)
    return workspace


def _cargo(*arguments: str, directory: Path) -> str:
    command = ("cargo", *arguments)
    try:
        done = subprocess.run(command, cwd=directory, capture_output=True, text=True)
    except OSError as error:
        raise Unavailable(f"cannot run cargo: {error}") from error
    if done.returncode != 0:
        raise Unavailable(f"{' '.join(command)} failed\n{done.stderr.rstrip()}")
    return done.stdout


def _git(root: Path, *arguments: str) -> str | None:
    command = ("git", "--no-optional-locks", "-C", str(root), *arguments)
    try:
        done = subprocess.run(command, capture_output=True, text=True)
    except OSError as error:
        raise Unavailable(f"cannot run git: {error}") from error
    return done.stdout.strip() if done.returncode == 0 else None


def revision_of(root: Path) -> str:
    top, commit = _git(root, "rev-parse", "--show-toplevel"), _git(root, "rev-parse", "HEAD")
    if top is None or commit is None or Path(top).resolve() != root:
        return "unknown, not a git checkout"
    changes = _git(root, "status", "--porcelain", "--", "crates", "Cargo.toml")
    return commit if changes == "" else f"{commit}-modified"


def _source(core: Path | None) -> tuple[str, ...]:
    if core is None:
        return ("--locked",)
    path = json.dumps((core.resolve() / "crates" / "core").as_posix())
    return ("--config", f'patch."{CORE_SOURCE}".playdqmj1-core.path={path}')


def _artifacts(output: str) -> list[Mapping]:
    messages = (json.loads(line) for line in output.splitlines())
    return [message for message in messages if message.get("reason") == "compiler-artifact"]


def _driver(artifacts: Iterable[Mapping]) -> Path:
    programs = [message["executable"] for message in artifacts if message.get("executable")]
    if len(programs) != 1:
        raise Unavailable(f"cargo built {len(programs)} programs for {PACKAGE}, expected one")
    return Path(programs[0])


def compiled_root(artifacts: Iterable[Mapping], wanted: Path | None) -> Path:
    expected = {f"playdqmj1_{name}" for name in CORE_CRATES}
    built = [
        (message["target"]["name"], Path(message["manifest_path"]).resolve().parent)
        for message in artifacts if message["target"]["name"] in expected
    ]
    roots = {folder.parents[1] for _, folder in built}
    if {name for name, _ in built} != expected or len(roots) != 1:
        raise Unavailable(f"cargo did not build one whole core, but {sorted(map(str, roots))}")
    root = roots.pop()
    if wanted is not None and root != wanted.resolve():
        raise Unavailable(
            f"the core of {wanted} was not compiled, cargo took {root} instead: the version "
            "of that core must satisfy the requirement on playdqmj1-core in Cargo.toml"
        )
    return root


def _scenes(core: CompiledCore, folder: Path) -> str:
    project = folder / "scene-export"
    sim, formats = core.crate("sim").as_posix(), core.crate("formats").as_posix()
    (project / "src").mkdir(parents=True)
    manifest = EXPORT_MANIFEST.format(sim=json.dumps(sim), formats=json.dumps(formats))
    source = EXPORT_SOURCE.read_text(encoding="ascii").replace("@SIM@", sim)
    (project / "Cargo.toml").write_text(manifest, encoding="utf-8")
    (project / "src" / "main.rs").write_text(source, encoding="utf-8")
    shutil.copyfile(REPOSITORY / LOCK_FILE, project / LOCK_FILE)
    return _cargo("run", "--quiet", f"--target-dir={folder / 'target'}", directory=project)


def _recorded_battles(core: CompiledCore) -> str:
    try:
        return (core.crate("sim") / RECORDED_BATTLES).read_text(encoding="ascii")
    except OSError as error:
        raise Unavailable(f"cannot read the recorded battles: {error}") from error


def _build(wanted: Path | None, folder: Path) -> CoreBuild:
    artifacts = _artifacts(_cargo(
        "build", "--release", "--quiet", "--package", PACKAGE, "--message-format=json",
        f"--target-dir={folder / 'target'}", *_source(wanted), directory=_copied_workspace(folder),
    ))
    root, driver = compiled_root(artifacts, wanted), _driver(artifacts)
    core = CompiledCore(root, revision_of(root))
    return CoreBuild(core, driver, _recorded_battles(core), _scenes(core, folder))


@contextmanager
def prepare(wanted: Path | None) -> Iterator[CoreBuild]:
    with TemporaryDirectory(prefix="dqmj1-harness-") as folder:
        yield _build(wanted, Path(folder).resolve())
