"""OpenCode as a FOAA harness: any provider OpenCode supports (OpenRouter, Fireworks, ...)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from foaa_harness_opencode import OpenCodeHarness, create

from foaa import HarnessPermissions, HarnessTask

FAKE = r"""#!/usr/bin/env python3
import json, os, sys
open(os.environ["ARGS_FILE"], "w").write(json.dumps(sys.argv[1:]))
print("Use MIT.")
"""


@pytest.fixture
def fake_opencode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    binary = tmp_path / "bin" / "opencode"
    binary.parent.mkdir()
    binary.write_text(FAKE)
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ['PATH']}")
    args = tmp_path / "args.json"
    monkeypatch.setenv("ARGS_FILE", str(args))
    return args


async def test_runs_with_the_model_and_the_agent_definition(
    fake_opencode: Path, tmp_path: Path
) -> None:
    task = HarnessTask(
        petal="p",
        assignment_id="a",
        instruction="Which license?",
        permissions=HarnessPermissions(),
        role_prompt="You are a licensing expert.",
    )
    done = await OpenCodeHarness(tmp_path, model="openrouter/deepseek/deepseek-chat").execute(task)
    args = json.loads(fake_opencode.read_text())

    assert done.succeeded and done.conclusion == "Use MIT."
    assert args[:3] == ["run", "--model", "openrouter/deepseek/deepseek-chat"]
    assert "licensing expert" in args[-1] and "Which license?" in args[-1]
    assert done.uncertainty and "does not report" in done.uncertainty


def test_the_plugin_factory(tmp_path: Path) -> None:
    assert isinstance(create({"model": "fireworks/x"}, tmp_path), OpenCodeHarness)
    with pytest.raises(ValueError, match="unknown option"):
        create({"nope": 1}, tmp_path)
