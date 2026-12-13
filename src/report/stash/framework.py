"""Load concept mappings and metric frameworks from their TOML files."""

import tomllib
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ValidationError

from report.stash.config import COMMON, FRAMEWORKS_DIR, MAPPINGS_DIR
from report.stash.errors import FrameworkException
from report.stash.records import Framework
from report.stash.toml_schemas import Check, FrameworkFile, MappingFile, Metric


def _read[M: BaseModel](path: Path, model: type[M]) -> M:
    """Parse one TOML file into its validated model."""
    try:
        with path.open("rb") as file:
            return model.model_validate(tomllib.load(file))
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
        raise FrameworkException(f"{path.name}: {error}") from error


def load_inputs(
    entry_point: str, folder: Path = MAPPINGS_DIR
) -> dict[str, tuple[str, ...]]:
    """Merge the common mapping with the file that claims this entry point."""
    common = _read(folder / f"{COMMON}.toml", MappingFile)
    claiming = [
        mapping
        for mapping in (
            _read(path, MappingFile)
            for path in sorted(folder.glob("*.toml"))
            if path.stem != COMMON
        )
        if mapping.mapping.entry_point == entry_point
    ]
    if len(claiming) > 1:
        names = ", ".join(mapping.mapping.name for mapping in claiming)
        raise FrameworkException(f"Entry point {entry_point} is claimed by {names}")

    inputs = dict(common.inputs)
    for mapping in claiming:
        inputs.update(mapping.inputs)

    return inputs


def load_framework(name: str, folder: Path = FRAMEWORKS_DIR) -> Framework:
    """Load a framework and apply it over the one it extends."""
    files = [_read(folder / f"{name}.toml", FrameworkFile)]
    parent = files[0].framework.extends
    if parent is not None:
        base = _read(folder / f"{parent}.toml", FrameworkFile)
        if base.framework.extends is not None:
            raise FrameworkException(f"{name} extends {parent}, which extends another")
        files.insert(0, base)

    derived: dict[str, tuple[str, ...]] = {}
    metrics: dict[str, Metric] = {}
    checks: dict[str, Check] = {}
    for file in files:
        derived.update(file.derived)
        metrics.update(file.metrics)
        checks.update(file.checks)

    _reject_cycles(derived)
    return Framework(name=name, derived=derived, metrics=metrics, checks=checks)


def _reject_cycles(derived: Mapping[str, tuple[str, ...]]) -> None:
    """Refuse a derived value that is built, directly or not, from itself."""

    def visit(name: str, path: tuple[str, ...]) -> None:
        """Walk one derived value's terms, carrying the names already on the path."""
        if name in path:
            raise FrameworkException(f"Derived value {name} is built from itself")
        for term in derived.get(name, ()):
            visit(term.lstrip("-"), (*path, name))

    for name in derived:
        visit(name, ())
