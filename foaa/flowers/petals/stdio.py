"""The stdio harness contract (spec 002, FR-005): any executable, in any language, is a harness.

FOAA writes one task as JSON to the executable's stdin and reads one outcome as JSON from its
stdout. While working, the executable MAY write progress lines to stderr, one JSON object each,
``{"tool": "<connection>/<tool>", "read_only": true}``; they are reported live. Other stderr
lines are kept only as diagnostics.

Task (version 1)::

    {"version": 1, "petal": "...", "assignment_id": "...", "instruction": "...",
     "objective": "...", "feedback": "...", "effort": "medium",
     "system_prompt": "...", "correlation_id": "...",
     "upstream": [{"petal": "...", "status": "...", "conclusion": "..."}],
     "permissions": {"tools": [...], "review_tools": [...], "restricted": [...], "skills": [...],
                     "rag_sources": [...], "read_only_tools_only": false,
                     "max_steps": 8, "max_tool_calls": 16}}

Outcome::

    {"conclusion": "...", "succeeded": true, "confidence": 0.8, "uncertainty": "...",
     "evidence": [{"claim": "...", "source": "..."}],
     "risks": [{"description": "...", "level": "low|medium|high"}],
     "actions": [{"target": "...", "read_only": false, "reviewed": false}],
     "sources": ["..."]}
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

from foaa.common import RiskLevel
from foaa.flowers.common import Evidence, Risk
from foaa.flowers.petals.harness import HarnessAction, HarnessOutcome, HarnessTask

CONTRACT_VERSION = 1
_TAIL = 1_500


def task_to_json(task: HarnessTask) -> str:
    """Serialize a task for an external harness (version 1)."""
    return json.dumps(
        {
            "version": CONTRACT_VERSION,
            "petal": task.petal,
            "assignment_id": task.assignment_id,
            "instruction": task.instruction,
            "objective": task.objective,
            "feedback": task.feedback,
            "effort": task.effort,
            "system_prompt": task.system_prompt,
            "correlation_id": task.correlation_id,
            "upstream": [asdict(u) for u in task.upstream],
            "permissions": {
                key: list(value) if isinstance(value, tuple) else value
                for key, value in asdict(task.permissions).items()
            },
        }
    )


def outcome_from_json(data: Mapping[str, Any]) -> HarnessOutcome:
    """Parse an outcome object; unknown fields are ignored for forward compatibility."""
    if not isinstance(data.get("conclusion"), str):
        raise ValueError("outcome needs a 'conclusion' string")
    risks = []
    for risk in data.get("risks") or []:
        level = str(risk.get("level", "low"))
        risks.append(Risk(str(risk.get("description", "")), RiskLevel(level)))
    confidence = data.get("confidence")
    return HarnessOutcome(
        conclusion=data["conclusion"],
        succeeded=bool(data.get("succeeded", True)),
        evidence=tuple(
            Evidence(str(e.get("claim", "")), e.get("source")) for e in data.get("evidence") or []
        ),
        risks=tuple(risks),
        uncertainty=data.get("uncertainty"),
        confidence=float(confidence) if confidence is not None else None,
        actions=tuple(action_from_json(a) for a in data.get("actions") or []),
        sources=tuple(str(s) for s in data.get("sources") or []),
    )


def action_from_json(data: Any) -> HarnessAction:
    if isinstance(data, str):
        return HarnessAction(data)
    return HarnessAction(
        str(data.get("target") or data.get("tool")),
        read_only=bool(data.get("read_only", False)),
        reviewed=bool(data.get("reviewed", False)),
    )


class StdioHarness:
    """A HarnessPort over any executable that speaks the stdio contract."""

    def __init__(
        self,
        command: Sequence[str],
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = 1_800,
    ) -> None:
        if not command:
            raise ValueError("a stdio harness needs a command")
        self.command = list(command)
        self.cwd = cwd
        self.env = dict(env) if env is not None else None
        self.timeout = timeout

    async def execute(self, task: HarnessTask) -> HarnessOutcome:
        process = await asyncio.create_subprocess_exec(
            *self.command,
            cwd=self.cwd,
            env=self.env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        diagnostics: list[str] = []

        async def read_progress() -> None:
            assert process.stderr is not None
            async for raw in process.stderr:
                line = raw.decode(errors="replace").strip()
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    diagnostics.append(line)
                    continue
                if isinstance(event, dict) and event.get("tool") and task.report is not None:
                    await task.report(action_from_json(event))

        async def talk() -> bytes:
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(task_to_json(task).encode())
            await process.stdin.drain()
            process.stdin.close()
            out = await process.stdout.read()
            await process.wait()
            return out

        try:
            stdout, _ = await asyncio.wait_for(
                asyncio.gather(talk(), read_progress()), timeout=self.timeout
            )
        except TimeoutError:
            process.kill()
            await process.wait()
            return HarnessOutcome(f"harness timed out after {self.timeout}s", succeeded=False)

        text = stdout.decode(errors="replace").strip()
        tail = "\n".join(diagnostics)[-_TAIL:]
        if process.returncode != 0:
            detail = (text or tail)[-_TAIL:]
            return HarnessOutcome(
                f"harness failed (exit {process.returncode}): {detail}",
                succeeded=False,
            )
        try:
            return outcome_from_json(json.loads(text.splitlines()[-1] if text else ""))
        except (ValueError, json.JSONDecodeError, AttributeError) as error:
            return HarnessOutcome(f"invalid outcome ({error}): {text[-_TAIL:]}", succeeded=False)
