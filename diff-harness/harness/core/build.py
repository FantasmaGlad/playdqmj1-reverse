from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from harness.errors import Unavailable

REPOSITORY = Path(__file__).resolve().parents[3]
PACKAGE = "dqmj1-inspect"
CORE_SOURCE = "https://github.com/FantasmaGlad/playdqmj1-core"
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
class CoreBuild:
    driver: Path
    recorded_battles: str
    scenes: str


@contextmanager
def _kept_lock_file() -> Iterator[None]:
    lock = REPOSITORY / "Cargo.lock"
    content = lock.read_bytes()
    try:
        yield
    finally:
        lock.write_bytes(content)


def _cargo(*arguments: str, directory: Path = REPOSITORY) -> str:
    command = ("cargo", *arguments)
    try:
        done = subprocess.run(command, cwd=directory, capture_output=True, text=True)
    except OSError as error:
        raise Unavailable(f"cannot run cargo: {error}") from error
    if done.returncode != 0:
        raise Unavailable(f"{' '.join(command)} failed\n{done.stderr.rstrip()}")
    return done.stdout


def _source(core: Path | None) -> tuple[str, ...]:
    if core is None:
        return ("--locked",)
    path = json.dumps((core.resolve() / "crates" / "core").as_posix())
    return ("--config", f'patch."{CORE_SOURCE}".playdqmj1-core.path={path}')


def _driver(source: tuple[str, ...]) -> Path:
    output = _cargo(
        "build", "--release", "--quiet", "--package", PACKAGE, "--message-format=json", *source
    )
    messages = (json.loads(line) for line in output.splitlines())
    programs = [message["executable"] for message in messages if message.get("executable")]
    if len(programs) != 1:
        raise Unavailable(f"cargo built {len(programs)} programs for {PACKAGE}, expected one")
    return Path(programs[0])


def _metadata(source: tuple[str, ...]) -> tuple[Path, dict[str, Path]]:
    metadata = json.loads(_cargo("metadata", "--format-version=1", *source))
    packages = {
        package["name"]: Path(package["manifest_path"]).parent for package in metadata["packages"]
    }
    return Path(metadata["target_directory"]), packages


def _scenes(target: Path, packages: dict[str, Path]) -> str:
    sim, formats = packages["playdqmj1-sim"].as_posix(), packages["playdqmj1-formats"].as_posix()
    project = target / "scene-export"
    (project / "src").mkdir(parents=True, exist_ok=True)
    manifest = EXPORT_MANIFEST.format(sim=json.dumps(sim), formats=json.dumps(formats))
    source = EXPORT_SOURCE.read_text(encoding="ascii").replace("@SIM@", sim)
    (project / "Cargo.toml").write_text(manifest, encoding="utf-8")
    (project / "src" / "main.rs").write_text(source, encoding="utf-8")
    (project / "Cargo.lock").write_bytes((REPOSITORY / "Cargo.lock").read_bytes())
    return _cargo("run", "--quiet", f"--target-dir={project / 'target'}", directory=project)


def _recorded_battles(packages: dict[str, Path]) -> str:
    path = packages["playdqmj1-sim"] / RECORDED_BATTLES
    try:
        return path.read_text(encoding="ascii")
    except OSError as error:
        raise Unavailable(f"cannot read the recorded battles: {error}") from error


def _build(core: Path | None) -> CoreBuild:
    source = _source(core)
    driver = _driver(source)
    target, packages = _metadata(source)
    return CoreBuild(driver, _recorded_battles(packages), _scenes(target, packages))


def prepare(core: Path | None) -> CoreBuild:
    if core is None:
        return _build(None)
    with _kept_lock_file():
        return _build(core)
