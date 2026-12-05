"""FOAA as an installed tool (spec 002): configure once, run a flower from any folder."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from foaa.cli import app, config, registry
from foaa.testing import FakeHarness, outcome

FLOWER = """
flower: research
center:
  planning:
    steps:
      - petal: researcher
        instruction: "Research: {objective}"
petals:
  researcher:
    kind: harness
    harness: fake
    policy:
      tools: [web/search]
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "home"
    (path / "flowers" / "research").mkdir(parents=True)
    (path / "flowers" / "research" / "flower.yaml").write_text(FLOWER)
    monkeypatch.setenv("FOAA_HOME", str(path))
    return path


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "project"
    path.mkdir()
    monkeypatch.chdir(path)
    return path


def _plugins(monkeypatch: pytest.MonkeyPatch, harness: Any, seen: list[Any] | None = None) -> None:
    def factory(options: dict[str, Any], workdir: Path) -> Any:
        if seen is not None:
            seen.append((dict(options), workdir))
        return harness

    monkeypatch.setattr(registry, "discover_plugins", lambda: {"fake": factory})


# -- flower lookup (FR-002) ----------------------------------------------------------------------


def test_flowers_are_found_by_path_project_then_catalog(home: Path, project: Path) -> None:
    assert config.find_flower("research", cwd=project, home=home) == (
        home / "flowers" / "research" / "flower.yaml"
    )

    (project / ".foaa").mkdir()
    (project / ".foaa" / "research.yaml").write_text(FLOWER)
    assert (
        config.find_flower("research", cwd=project, home=home)
        == project / ".foaa" / "research.yaml"
    )

    explicit = project / "elsewhere.yaml"
    explicit.write_text(FLOWER)
    assert config.find_flower(str(explicit), cwd=project, home=home) == explicit


def test_an_unknown_flower_lists_every_place_searched(home: Path, project: Path) -> None:
    with pytest.raises(LookupError) as error:
        config.find_flower("ghost", cwd=project, home=home)
    message = str(error.value)
    assert str(project / ".foaa" / "ghost.yaml") in message
    assert str(home / "flowers" / "ghost" / "flower.yaml") in message


def test_list_flowers_shows_the_catalog(home: Path, project: Path) -> None:
    assert [name for name, _ in config.list_flowers(cwd=project, home=home)] == ["research"]


# -- config (FR-003) ------------------------------------------------------------------------------


def test_config_is_optional(home: Path) -> None:
    loaded = config.load_config(home)
    assert loaded.harnesses == {} and loaded.models == {}


def test_config_is_strict(home: Path) -> None:
    (home / "config.yaml").write_text("harnesses:\n  x: {plugin: fake, optoins: {}}\n")
    with pytest.raises(config.ConfigError, match=r"harnesses\.x: unknown key 'optoins'"):
        config.load_config(home)


# -- harness registry (FR-004, FR-005) ------------------------------------------------------------


def test_aliases_pass_config_and_petal_options_to_the_plugin(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []
    _plugins(monkeypatch, FakeHarness(), seen)
    (home / "config.yaml").write_text(
        "harnesses:\n  cheap:\n    plugin: fake\n    options: {model: deepseek, timeout: 60}\n"
    )
    factories = registry.build_harnesses(config.load_config(home), workdir=project)

    factories["cheap"]({"timeout": 30})
    factories["fake"]({})

    assert seen == [({"model": "deepseek", "timeout": 30}, project), ({}, project)]


def test_command_entries_become_stdio_harnesses(home: Path, project: Path) -> None:
    from foaa.flowers.petals import StdioHarness

    (home / "config.yaml").write_text("harnesses:\n  mine:\n    command: [my-harness, --fast]\n")
    harness = registry.build_harnesses(config.load_config(home), workdir=project)["mine"]({})
    assert isinstance(harness, StdioHarness)
    assert harness.command == ["my-harness", "--fast"] and harness.cwd == str(project)


def test_an_alias_to_a_missing_plugin_fails_naming_installed_ones(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _plugins(monkeypatch, FakeHarness())
    (home / "config.yaml").write_text("harnesses:\n  x:\n    plugin: nope\n")
    with pytest.raises(
        config.ConfigError, match=r"plugin 'nope' is not installed; installed: \['fake'\]"
    ):
        registry.build_harnesses(config.load_config(home), workdir=project)


# -- model presets (FR-008) -----------------------------------------------------------------------


def test_presets_resolve_endpoint_and_key_variable(home: Path) -> None:
    (home / "config.yaml").write_text(
        "models:\n"
        "  router: {preset: openrouter, model: deepseek/deepseek-chat}\n"
        "  fw: {preset: fireworks, model: accounts/fireworks/models/x, api_key_env: MY_FW}\n"
    )
    loaded = config.load_config(home)
    router = registry.model_settings(loaded.models["router"])
    fw = registry.model_settings(loaded.models["fw"])
    assert router == (
        "openai",
        "https://openrouter.ai/api/v1",
        "OPENROUTER_API_KEY",
        "deepseek/deepseek-chat",
    )
    assert fw[1:3] == ("https://api.fireworks.ai/inference/v1", "MY_FW")


def test_a_missing_key_fails_only_when_the_model_is_used(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    (home / "config.yaml").write_text("models:\n  router: {preset: openrouter, model: m}\n")
    models = registry.build_models(config.load_config(home))  # no error yet
    assert "router" in models
    with pytest.raises(config.ConfigError, match="OPENROUTER_API_KEY"):
        models["router"]


# -- the commands (FR-001, FR-006, FR-007) --------------------------------------------------------


def test_run_shows_the_agents_live_and_exits_zero(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from foaa import HarnessAction, HarnessTask

    async def work(task: HarnessTask) -> Any:
        assert task.report is not None
        await task.report(HarnessAction("web/search", read_only=True))
        return outcome(
            "MIT fits", confidence=0.9, actions=[HarnessAction("web/search", read_only=True)]
        )

    seen: list[Any] = []
    _plugins(monkeypatch, FakeHarness(work), seen)

    code = app.main(["run", "research", "license for my lib", "--no-color"])

    out = capsys.readouterr().out
    assert code == 0
    assert "researcher" in out and "web/search" in out and "completed" in out
    assert "MIT fits" in out
    assert seen[0][1] == project  # the work happens where you are


def test_run_escalated_exits_two_and_json_is_machine_readable(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _plugins(monkeypatch, FakeHarness(outcome("did things", actions=["prod/drop_db"])))

    code = app.main(["run", "research", "x", "--json"])

    data = json.loads(capsys.readouterr().out)
    assert code == 2
    assert data["status"] == "escalated"
    assert data["results"][0]["petal"] == "researcher"


def test_run_can_write_the_decision_to_a_file(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _plugins(monkeypatch, FakeHarness(outcome("report body", confidence=0.8)))
    assert app.main(["run", "research", "x", "--quiet", "--out", "decision.md"]) == 0
    text = (project / "decision.md").read_text()
    assert "report body" in text and "completed" in text


def test_validate_reports_ok_or_exact_problems(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    harness = FakeHarness()
    _plugins(monkeypatch, harness)
    assert app.main(["validate", "research"]) == 0
    assert harness.tasks == []  # nothing ran

    bad = project / "bad.yaml"
    bad.write_text(FLOWER.replace("harness: fake", "harness: nope"))
    assert app.main(["validate", str(bad)]) == 1
    assert "petals.researcher.harness: unknown harness 'nope'" in capsys.readouterr().err


def test_flowers_and_harnesses_commands_list_what_is_available(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _plugins(monkeypatch, FakeHarness())
    assert app.main(["flowers"]) == 0
    assert "research" in capsys.readouterr().out
    assert app.main(["harnesses"]) == 0
    assert "fake" in capsys.readouterr().out


def test_python_dash_m_foaa_is_the_same_cli() -> None:
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-m", "foaa", "--help"], capture_output=True, text=True, env=os.environ
    )
    assert done.returncode == 0 and "run" in done.stdout
