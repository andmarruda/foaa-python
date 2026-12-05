"""Where things live: the optional ``config.yaml`` and the flower catalog (spec 002, FR-002/003).

``FOAA_HOME`` (default ``~/.config/foaa``) holds::

    config.yaml            optional: harness aliases, models, defaults
    flowers/<name>/flower.yaml   or   flowers/<name>.yaml

A project may keep its own flowers in ``./.foaa/``; they win over the catalog.
"""

from __future__ import annotations

import json
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from foaa.common import FoaaError

FLOWER_SUFFIXES = (".yaml", ".yml", ".json", ".toml")


class ConfigError(FoaaError):
    """The configuration cannot be used; the message names the exact key."""


@dataclass(frozen=True)
class HarnessEntry:
    name: str
    plugin: str | None = None
    command: tuple[str, ...] = ()
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ModelEntry:
    name: str
    preset: str
    model: str
    api_key_env: str | None = None
    base_url: str | None = None
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    harnesses: Mapping[str, HarnessEntry] = field(default_factory=dict)
    models: Mapping[str, ModelEntry] = field(default_factory=dict)
    path: Path | None = None


def foaa_home() -> Path:
    return Path(os.environ.get("FOAA_HOME") or Path.home() / ".config" / "foaa")


def read_data_file(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix in {".yaml", ".yml"}:
        try:
            import yaml
        except ImportError as error:  # pragma: no cover - depends on the environment
            raise ConfigError(f"{path.name}: YAML needs `pip install foaa[cli]`") from error
        return yaml.safe_load(text) or {}
    if suffix == ".json":
        return json.loads(text)
    if suffix == ".toml":
        return tomllib.loads(text)
    raise ConfigError(f"{path.name}: unsupported format {suffix!r}")


def load_config(home: Path | None = None) -> Config:
    home = home or foaa_home()
    path = next(
        (home / f"config{s}" for s in FLOWER_SUFFIXES if (home / f"config{s}").is_file()), None
    )
    if path is None:
        return Config()
    data = read_data_file(path)
    if not isinstance(data, Mapping):
        raise ConfigError(f"{path.name}: expected a mapping")
    _known(data, {"harnesses", "models", "version"}, "config")
    return Config(
        harnesses={
            str(name): _harness(str(name), spec)
            for name, spec in (data.get("harnesses") or {}).items()
        },
        models={
            str(name): _model(str(name), spec) for name, spec in (data.get("models") or {}).items()
        },
        path=path,
    )


def _harness(name: str, spec: Any) -> HarnessEntry:
    where = f"harnesses.{name}"
    if not isinstance(spec, Mapping):
        raise ConfigError(f"{where}: expected a mapping")
    _known(spec, {"plugin", "command", "options"}, where)
    plugin, command = spec.get("plugin"), spec.get("command")
    if bool(plugin) == bool(command):
        raise ConfigError(f"{where}: set exactly one of plugin or command")
    if command is not None and (isinstance(command, str) or not isinstance(command, list)):
        raise ConfigError(f"{where}.command: expected a list such as [my-harness, --flag]")
    options = spec.get("options") or {}
    if not isinstance(options, Mapping):
        raise ConfigError(f"{where}.options: expected a mapping")
    return HarnessEntry(
        name, str(plugin) if plugin else None, tuple(str(c) for c in command or ()), dict(options)
    )


def _model(name: str, spec: Any) -> ModelEntry:
    where = f"models.{name}"
    if not isinstance(spec, Mapping):
        raise ConfigError(f"{where}: expected a mapping")
    _known(spec, {"preset", "model", "api_key_env", "base_url", "options"}, where)
    for key in ("preset", "model"):
        if not isinstance(spec.get(key), str):
            raise ConfigError(f"{where}.{key}: required")
    return ModelEntry(
        name,
        spec["preset"],
        spec["model"],
        spec.get("api_key_env"),
        spec.get("base_url"),
        dict(spec.get("options") or {}),
    )


def _known(spec: Mapping[str, Any], allowed: set[str], where: str) -> None:
    for key in spec:
        if key not in allowed:
            raise ConfigError(f"{where}: unknown key {key!r}; allowed: {sorted(allowed)}")


# -- the flower catalog ---------------------------------------------------------------------------


def _candidates(name: str, base: Path) -> list[Path]:
    return [base / f"{name}{s}" for s in FLOWER_SUFFIXES] + [
        base / name / f"flower{s}" for s in FLOWER_SUFFIXES
    ]


def find_flower(ref: str, *, cwd: Path | None = None, home: Path | None = None) -> Path:
    """Explicit path, then ``./.foaa/``, then ``$FOAA_HOME/flowers/``."""
    cwd, home = cwd or Path.cwd(), home or foaa_home()
    explicit = Path(ref).expanduser()
    if not explicit.is_absolute():
        explicit = cwd / explicit
    if explicit.is_file():
        return explicit
    if explicit.is_dir():
        for candidate in _candidates("flower", explicit)[: len(FLOWER_SUFFIXES)]:
            if candidate.is_file():
                return candidate
    searched = [explicit]
    for base in (cwd / ".foaa", home / "flowers"):
        for candidate in _candidates(ref, base):
            searched.append(candidate)
            if candidate.is_file():
                return candidate
    shown = "\n  ".join(str(p) for p in searched)
    raise LookupError(f"flower {ref!r} not found. Searched:\n  {shown}")


def list_flowers(*, cwd: Path | None = None, home: Path | None = None) -> list[tuple[str, Path]]:
    cwd, home = cwd or Path.cwd(), home or foaa_home()
    found: dict[str, Path] = {}
    for base in (home / "flowers", cwd / ".foaa"):  # project entries override the catalog
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if entry.is_file() and entry.suffix in FLOWER_SUFFIXES:
                found[entry.stem] = entry
            elif entry.is_dir():
                for candidate in _candidates("flower", entry)[: len(FLOWER_SUFFIXES)]:
                    if candidate.is_file():
                        found[entry.name] = candidate
                        break
    return sorted(found.items())
