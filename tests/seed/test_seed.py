"""Seed: a flower defined as data (flower.yaml), grown into a running center.

The seed is the agentic definition: center, petals (persona, skills, policy, effort), plan,
and reinference. Execution stays outside: harnesses and models are injected when it grows.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from foaa import DecisionStatus, HarnessTask, event_types
from foaa.seed import Seed, SeedError
from foaa.testing import FakeCommandRunner, FakeHarness, command_result, outcome

FLOWER: dict[str, Any] = {
    "flower": "frontend",
    "center": {
        "max_rounds": 3,
        "planning": {
            "steps": [
                {"petal": "coder", "instruction": "Build: {objective}"},
                {"petal": "build", "instruction": "Build the app", "after": ["coder"]},
            ]
        },
        "reinference": {"repair": {"build": "coder"}},
    },
    "petals": {
        "coder": {
            "kind": "harness",
            "harness": "fake",
            "description": "senior React engineer",
            "prompt": "You are a senior React engineer.",
            "effort": "high",
            "policy": {"tools": ["claude/Edit"], "restricted": ["claude/Bash*"]},
        },
        "build": {
            "kind": "command",
            "command": ["npm", "run", "build"],
            "policy": {"tools": ["command/npm"]},
        },
    },
}


def _grow(data: dict[str, Any], harness: FakeHarness, runner: FakeCommandRunner, **kw: Any) -> Any:
    return Seed(data, **kw).grow(harnesses={"fake": lambda options: harness}, runner=runner)


async def test_a_seed_grows_into_a_working_flower() -> None:
    harness = FakeHarness(outcome("v1"), outcome("v2"))
    runner = FakeCommandRunner(command_result(1, "TS2322"), command_result(0, "built"))

    center = _grow(FLOWER, harness, runner)
    decision = await center.handle("a counter")

    assert decision.status is DecisionStatus.COMPLETED
    assert decision.rounds == 2
    assert harness.tasks[0].instruction == "Build: a counter"
    assert harness.tasks[0].effort == "high"
    assert harness.tasks[0].role_prompt == "You are a senior React engineer."
    assert set(harness.tasks[0].permissions.restricted) == {"claude/Bash*"}
    assert "TS2322" in (harness.tasks[1].feedback or "")


async def test_yaml_file_with_skill_files_relative_to_the_seed(tmp_path: Path) -> None:
    pytest.importorskip("yaml")
    skill = tmp_path / "skills" / "react-conventions" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\ndescription: house rules\n---\nUse function components only.\n")
    (tmp_path / "flower.yaml").write_text(
        """
flower: frontend
center:
  planning:
    steps:
      - petal: coder
petals:
  coder:
    kind: harness
    harness: fake
    prompt: |
      You are a senior React engineer.
    skills:
      - skills/react-conventions/SKILL.md
"""
    )
    harness = FakeHarness(outcome("done"))

    center = Seed.from_file(tmp_path / "flower.yaml").grow(harnesses={"fake": lambda o: harness})
    decision = await center.handle("a counter")

    assert decision.status is DecisionStatus.COMPLETED
    task: HarnessTask = harness.tasks[0]
    assert [s.name for s in task.skills] == ["react-conventions"]
    assert "Use function components only." in task.system_prompt


async def test_json_seeds_need_no_optional_dependency(tmp_path: Path) -> None:
    path = tmp_path / "flower.json"
    path.write_text(json.dumps(FLOWER))
    harness = FakeHarness(outcome("ok"))
    center = Seed.from_file(path).grow(
        harnesses={"fake": lambda o: harness}, runner=FakeCommandRunner(command_result(0))
    )
    assert (await center.handle("x")).status is DecisionStatus.COMPLETED


def test_harness_options_are_passed_to_the_factory() -> None:
    received: list[dict[str, Any]] = []
    data = {
        "flower": "f",
        "center": {"planning": {"steps": [{"petal": "p"}]}},
        "petals": {"p": {"kind": "harness", "harness": "h", "options": {"model": "sonnet"}}},
    }

    def factory(options: dict[str, Any]) -> FakeHarness:
        received.append(dict(options))
        return FakeHarness()

    Seed(data).grow(harnesses={"h": factory})
    assert received == [{"model": "sonnet"}]


async def test_commands_without_policy_stay_denied_by_default() -> None:
    data = json.loads(json.dumps(FLOWER))
    del data["petals"]["build"]["policy"]
    harness = FakeHarness(outcome("ok"), outcome("ok"), outcome("ok"))
    runner = FakeCommandRunner()
    bus_center = _grow(data, harness, runner)

    decision = await bus_center.handle("x")

    assert decision.status is DecisionStatus.ESCALATED
    assert runner.calls == []
    assert bus_center.bus.events(event_types.ACTION_DENIED)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.pop("flower"), "flower: required"),
        (lambda d: d["center"].pop("planning"), "center.planning: steps are required"),
        (lambda d: d["petals"]["coder"].update(harness="nope"), "petals.coder.harness: unknown"),
        (lambda d: d["petals"]["coder"].update(kind="robot"), "petals.coder.kind"),
        (
            lambda d: d["center"]["planning"]["steps"].append({"petal": "ghost"}),
            "center.planning.steps[2].petal: unknown petal 'ghost'",
        ),
        (lambda d: d["petals"]["build"].pop("command"), "petals.build.command: required"),
        (lambda d: d["petals"]["coder"]["policy"].update(toolz=["x"]), "unknown key 'toolz'"),
        (
            lambda d: d["center"]["reinference"].update(repair={"build": "ghost"}),
            "center.reinference.repair: unknown petal 'ghost'",
        ),
    ],
)
def test_invalid_seeds_fail_early_with_the_exact_path(mutate: Any, message: str) -> None:
    data = json.loads(json.dumps(FLOWER))
    mutate(data)
    with pytest.raises(SeedError, match=message.replace("[", r"\[").replace("]", r"\]")):
        Seed(data).grow(harnesses={"fake": lambda o: FakeHarness()})
