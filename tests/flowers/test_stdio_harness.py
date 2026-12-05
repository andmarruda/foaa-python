"""The stdio contract (spec 002, FR-005): any executable can be a harness."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from foaa import HarnessPermissions, HarnessTask
from foaa.flowers.petals import StdioHarness, task_to_json


def _task() -> HarnessTask:
    return HarnessTask(
        petal="researcher",
        assignment_id="a1",
        instruction="find licenses",
        permissions=HarnessPermissions(tools=("web/*",)),
        objective="open-source plan",
    )


def _script(tmp_path: Path, body: str) -> list[str]:
    path = tmp_path / "harness.py"
    path.write_text(body)
    return [sys.executable, str(path)]


def test_task_json_is_a_stable_documented_shape() -> None:
    data = json.loads(task_to_json(_task()))
    assert data["version"] == 1
    assert data["petal"] == "researcher"
    assert data["permissions"]["tools"] == ["web/*"]
    assert "report" not in data


async def test_an_executable_receives_the_task_and_returns_an_outcome(tmp_path: Path) -> None:
    command = _script(
        tmp_path,
        """
import json, sys
task = json.load(sys.stdin)
print(json.dumps({
    "conclusion": "done: " + task["instruction"],
    "confidence": 0.7,
    "evidence": [{"claim": "MIT is permissive", "source": "https://opensource.org"}],
    "actions": [{"target": "web/search", "read_only": True}],
}))
""",
    )
    done = await StdioHarness(command).execute(_task())

    assert done.succeeded
    assert done.conclusion == "done: find licenses"
    assert done.confidence == 0.7
    assert done.evidence[0].source == "https://opensource.org"
    assert done.actions[0].target == "web/search" and done.actions[0].read_only


async def test_progress_lines_on_stderr_are_reported_live(tmp_path: Path) -> None:
    command = _script(
        tmp_path,
        """
import json, sys
json.load(sys.stdin)
print(json.dumps({"tool": "web/search"}), file=sys.stderr, flush=True)
print(json.dumps({"conclusion": "ok"}))
""",
    )
    seen: list[str] = []

    async def report(action: object) -> None:
        seen.append(action.target)  # type: ignore[attr-defined]

    task = _task()
    object.__setattr__(task, "report", report)
    await StdioHarness(command).execute(task)
    assert seen == ["web/search"]


async def test_invalid_output_or_exit_code_fails_with_the_tail(tmp_path: Path) -> None:
    bad_json = await StdioHarness(_script(tmp_path, "print('not json')")).execute(_task())
    assert not bad_json.succeeded and "not json" in bad_json.conclusion

    crashed = await StdioHarness(
        _script(tmp_path, "import sys; print('boom', file=sys.stderr); sys.exit(3)")
    ).execute(_task())
    assert not crashed.succeeded and "exit 3" in crashed.conclusion
