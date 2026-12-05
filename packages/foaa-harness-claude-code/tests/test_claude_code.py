"""Claude Code as a FOAA harness: permissions before, live tool use, evidence after."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from foaa_harness_claude_code import ClaudeCodeHarness, create, parse_evidence

from foaa import HarnessAction, HarnessPermissions, HarnessTask

FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys
open(os.environ["ARGS_FILE"], "w").write(json.dumps(sys.argv[1:]))
events = [
    {"type": "system", "subtype": "init"},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "WebSearch", "input": {"query": "secret query"}}]}},
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "WebFetch"}]}},
    {"type": "result", "is_error": False, "total_cost_usd": 0.12, "permission_denials": [],
     "result": "MIT is the best fit.\n\n```foaa-evidence\n" + json.dumps({
        "confidence": 0.8,
        "sources": [{"claim": "MIT allows commercial use", "url": "https://opensource.org/license/mit", "date": "2026-11-01"}]
     }) + "\n```"},
]
for event in events:
    print(json.dumps(event), flush=True)
"""


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    binary = tmp_path / "bin" / "claude"
    binary.parent.mkdir()
    binary.write_text(FAKE_CLAUDE)
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ['PATH']}")
    args = tmp_path / "args.json"
    monkeypatch.setenv("ARGS_FILE", str(args))
    return args


def _task(**permissions: object) -> HarnessTask:
    return HarnessTask(
        petal="licensing",
        assignment_id="a1",
        instruction="Which license?",
        permissions=HarnessPermissions(**permissions),  # type: ignore[arg-type]
        role_prompt="You are an open-source licensing expert.",
    )


async def test_policy_becomes_claude_code_permissions(fake_claude: Path, tmp_path: Path) -> None:
    task = _task(
        tools=("claude/WebFetch", "claude/WebSearch", "other/thing"),
        restricted=("claude/Bash*", "claude/Write"),
    )
    await ClaudeCodeHarness(tmp_path).execute(task)
    args = json.loads(fake_claude.read_text())

    assert args[args.index("--allowedTools") + 1] == "WebFetch,WebSearch"
    assert args[args.index("--disallowedTools") + 1] == "Bash,Write"
    assert args[args.index("--permission-mode") + 1] == "dontAsk"
    assert "licensing expert" in args[args.index("--append-system-prompt") + 1]
    assert "foaa-evidence" in args[args.index("-p") + 1]


async def test_tool_use_is_reported_live_without_arguments(
    fake_claude: Path, tmp_path: Path
) -> None:
    seen: list[HarnessAction] = []

    async def report(action: HarnessAction) -> None:
        seen.append(action)

    task = _task()
    object.__setattr__(task, "report", report)
    done = await ClaudeCodeHarness(tmp_path).execute(task)

    assert [a.target for a in seen] == ["claude/WebSearch", "claude/WebFetch"]
    assert all(a.read_only for a in seen)
    assert [a.target for a in done.actions] == ["claude/WebSearch", "claude/WebFetch"]
    assert "secret query" not in repr(done)


async def test_the_evidence_block_becomes_sources_and_confidence(
    fake_claude: Path, tmp_path: Path
) -> None:
    done = await ClaudeCodeHarness(tmp_path).execute(_task())

    assert done.succeeded
    assert done.conclusion == "MIT is the best fit."
    assert done.confidence == 0.8
    assert done.evidence[0].source == "https://opensource.org/license/mit (2026-11-01)"
    assert any("cost" in e.claim for e in done.evidence)


def test_parse_evidence_tolerates_missing_or_broken_blocks() -> None:
    assert parse_evidence("plain answer") == ("plain answer", None, ())
    text, confidence, sources = parse_evidence("ans\n```foaa-evidence\n{not json\n```")
    assert text.startswith("ans") and confidence is None and sources == ()


async def test_a_missing_binary_is_a_failed_outcome_not_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    done = await ClaudeCodeHarness(tmp_path).execute(_task())
    assert not done.succeeded and "claude" in done.conclusion


def test_the_plugin_factory_validates_options(tmp_path: Path) -> None:
    harness = create(
        {"model": "sonnet", "env": {"ANTHROPIC_BASE_URL": "https://openrouter.ai/api"}}, tmp_path
    )
    assert isinstance(harness, ClaudeCodeHarness) and harness.model == "sonnet"
    with pytest.raises(ValueError, match="unknown option 'modle'"):
        create({"modle": "x"}, tmp_path)
