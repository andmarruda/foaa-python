"""Harness plugins and model presets: who executes and who thinks (spec 002, FR-004/005/008).

FOAA ships no harness. Plugins register a factory in the ``foaa.harnesses`` entry-point group::

    [project.entry-points."foaa.harnesses"]
    claude = "foaa_harness_claude_code:create"

    def create(options: dict, workdir: Path) -> HarnessPort: ...

A config entry may alias a plugin with options, or point at any executable that speaks the
stdio contract (:class:`~foaa.flowers.petals.StdioHarness`).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from foaa.cli.config import Config, ConfigError, ModelEntry
from foaa.common import FoaaError
from foaa.flowers.common import ModelPort
from foaa.flowers.petals import HarnessPort, StdioHarness
from foaa.seed import HarnessFactory

PluginFactory = Callable[[dict[str, Any], Path], HarnessPort]
ENTRY_POINT_GROUP = "foaa.harnesses"

PRESETS: dict[str, tuple[str, str | None, str | None]] = {
    # preset: (client, base_url, default key variable)
    "openrouter": ("openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "fireworks": ("openai", "https://api.fireworks.ai/inference/v1", "FIREWORKS_API_KEY"),
    "openai": ("openai", None, "OPENAI_API_KEY"),
    "openai-compatible": ("openai", None, None),
    "anthropic": ("anthropic", None, "ANTHROPIC_API_KEY"),
}


def discover_plugins() -> dict[str, PluginFactory]:
    """Every installed harness plugin, by entry-point name."""
    return {ep.name: ep.load() for ep in entry_points(group=ENTRY_POINT_GROUP)}


def build_harnesses(config: Config, *, workdir: Path) -> dict[str, HarnessFactory]:
    """Harness factories for a seed: installed plugins by name, plus config aliases."""
    plugins = discover_plugins()
    factories: dict[str, HarnessFactory] = {
        name: _bind(plugin, {}, workdir) for name, plugin in plugins.items()
    }
    for name, entry in config.harnesses.items():
        if entry.command:
            factories[name] = _stdio(list(entry.command), workdir)
            continue
        assert entry.plugin is not None
        if entry.plugin not in plugins:
            raise ConfigError(
                f"harnesses.{name}: plugin {entry.plugin!r} is not installed; "
                f"installed: {sorted(plugins)}"
            )
        factories[name] = _bind(plugins[entry.plugin], entry.options, workdir)
    return factories


def _stdio(command: list[str], workdir: Path) -> HarnessFactory:
    def factory(options: dict[str, Any]) -> HarnessPort:
        return StdioHarness(command, cwd=str(workdir), timeout=options.get("timeout", 1_800))

    return factory


def _bind(plugin: PluginFactory, defaults: Mapping[str, Any], workdir: Path) -> HarnessFactory:
    def factory(options: dict[str, Any]) -> HarnessPort:
        return plugin({**defaults, **options}, workdir)

    return factory


# -- models -------------------------------------------------------------------------------------


def model_settings(entry: ModelEntry) -> tuple[str, str | None, str | None, str]:
    """(client kind, base url, key variable, model id) for a configured model."""
    if entry.preset not in PRESETS:
        raise ConfigError(
            f"models.{entry.name}.preset: unknown preset {entry.preset!r}; known: {sorted(PRESETS)}"
        )
    client, base_url, key_env = PRESETS[entry.preset]
    return client, entry.base_url or base_url, entry.api_key_env or key_env, entry.model


class LazyModels(Mapping[str, ModelPort]):
    """Models are built on first use, so a missing key only fails the flower that needs it."""

    def __init__(self, entries: Mapping[str, ModelEntry]) -> None:
        self._entries = dict(entries)
        self._built: dict[str, ModelPort] = {}

    def __getitem__(self, name: str) -> ModelPort:
        if name not in self._built:
            self._built[name] = _build_model(self._entries[name])
        return self._built[name]

    def __contains__(self, name: object) -> bool:  # never builds (no key needed to ask)
        return name in self._entries

    def __iter__(self) -> Iterator[str]:
        return iter(self._entries)

    def __len__(self) -> int:
        return len(self._entries)


def build_models(config: Config) -> LazyModels:
    for entry in config.models.values():
        model_settings(entry)  # validate presets early
    return LazyModels(config.models)


def _build_model(entry: ModelEntry) -> ModelPort:
    from foaa.adapters import create_model

    client_kind, base_url, key_env, model = model_settings(entry)
    api_key = os.environ.get(key_env) if key_env else None
    if key_env and not api_key:
        raise ConfigError(f"models.{entry.name}: set the {key_env} environment variable")
    try:
        return create_model(
            client_kind, model=model, api_key=api_key, base_url=base_url, options=entry.options
        )
    except FoaaError as error:
        raise ConfigError(f"models.{entry.name}: {error}") from error
