"""Claude Code as a FOAA harness (spec 002). FOAA governs; Claude Code executes."""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from foaa import Evidence, HarnessAction, HarnessOutcome, HarnessTask, Risk, RiskLevel

__all__ = ["ClaudeCodeHarness", "create", "parse_evidence"]

READ_ONLY_TOOLS = {"Read", "Glob", "Grep", "LS", "WebSearch", "WebFetch", "TodoWrite"}
PREFIX = "claude/"
_OPTIONS = {"model", "timeout", "max_turns", "env", "extra_args", "binary", "evidence"}
_EVIDENCE = re.compile(r"```foaa-evidence\s*(.*?)```", re.DOTALL)

EVIDENCE_INSTRUCTION = """
When you finish, end your final answer with exactly one fenced block:
```foaa-evidence
{"confidence": 0.0, "sources": [{"claim": "...", "url": "...", "date": "YYYY-MM-DD or unknown"}]}
```
List only sources you actually opened. Confidence (0 to 1) is how well they support your answer.
""".strip()


def create(options: Mapping[str, Any], workdir: Path) -> ClaudeCodeHarness:
    """Entry point registered as ``claude`` in ``foaa.harnesses``."""
    for key in options:
        if key not in _OPTIONS:
            raise ValueError(f"claude harness: unknown option {key!r}; allowed: {sorted(_OPTIONS)}")
    return ClaudeCodeHarness(workdir, **options)


def parse_evidence(text: str) -> tuple[str, float | None, tuple[Evidence, ...]]:
    """Split the answer from its ``foaa-evidence`` block (tolerant of a missing or bad block)."""
    match = _EVIDENCE.search(text)
    if not match:
        return text.strip(), None, ()
    answer = (text[: match.start()] + text[match.end() :]).strip()
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return answer, None, ()
    confidence = data.get("confidence")
    sources = []
    for source in data.get("sources") or []:
        url = source.get("url") or source.get("source")
        date = source.get("date")
        where = f"{url} ({date})" if url and date and date != "unknown" else url
        sources.append(Evidence(str(source.get("claim", "")), where))
    return (
        answer,
        float(confidence) if isinstance(confidence, int | float) else None,
        tuple(sources),
    )


def _names(patterns: Sequence[str], *, strip_wildcard: bool) -> list[str]:
    names = []
    for pattern in patterns:
        if not pattern.startswith(PREFIX):
            continue
        name = pattern.removeprefix(PREFIX)
        if strip_wildcard and name.endswith("*") and "(" not in name:
            name = name[:-1]
        if not name or "*" in name.replace("(*)", "").split("(")[0]:
            continue  # "claude/*" or mid-pattern wildcards: nothing precise to pass on
        names.append(name)
    return names


class ClaudeCodeHarness:
    """A HarnessPort over ``claude -p --output-format stream-json``."""

    def __init__(
        self,
        workdir: Path,
        *,
        model: str | None = None,
        timeout: float = 1_800,
        max_turns: int | None = None,
        env: Mapping[str, str] | None = None,
        extra_args: Sequence[str] = (),
        binary: str = "claude",
        evidence: bool = True,
    ) -> None:
        self.workdir = Path(workdir)
        self.model = model
        self.timeout = timeout
        self.max_turns = max_turns
        self.env = {k: os.path.expandvars(str(v)) for k, v in (env or {}).items()}
        self.extra_args = list(extra_args)
        self.binary = binary
        self.evidence = evidence

    def command(self, task: HarnessTask) -> list[str]:
        prompt = _prompt(task) + ("\n\n" + EVIDENCE_INSTRUCTION if self.evidence else "")
        max_turns = self.max_turns or task.permissions.max_steps * 4
        command = [
            self.binary, "-p", prompt,
            "--output-format", "stream-json", "--verbose",
            "--permission-mode", "dontAsk",
            "--max-turns", str(max_turns),
        ]  # fmt: skip
        allowed = _names(task.permissions.tools, strip_wildcard=False)
        denied = _names(task.permissions.restricted, strip_wildcard=True)
        if allowed:
            command += ["--allowedTools", ",".join(allowed)]
        if denied:
            command += ["--disallowedTools", ",".join(denied)]
        if task.system_prompt:
            command += ["--append-system-prompt", task.system_prompt]
        if self.model:
            command += ["--model", self.model]
        return command + self.extra_args

    async def execute(self, task: HarnessTask) -> HarnessOutcome:
        try:
            process = await asyncio.create_subprocess_exec(
                *self.command(task),
                cwd=self.workdir,
                env={**os.environ, **self.env},
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=16 * 1024 * 1024,
            )
        except FileNotFoundError:
            return HarnessOutcome(
                f"`{self.binary}` not found on PATH: install Claude Code and log in once",
                succeeded=False,
            )

        actions: list[HarnessAction] = []
        result: dict[str, Any] = {}

        async def read() -> None:
            assert process.stdout is not None
            async for raw in process.stdout:
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "assistant":
                    for block in event.get("message", {}).get("content", []):
                        if block.get("type") != "tool_use":
                            continue
                        name = str(block.get("name"))
                        action = HarnessAction(PREFIX + name, read_only=name in READ_ONLY_TOOLS)
                        actions.append(action)
                        if task.report is not None:
                            await task.report(action)
                elif event.get("type") == "result":
                    result.update(event)
            await process.wait()

        try:
            await asyncio.wait_for(read(), timeout=self.timeout)
        except TimeoutError:
            process.kill()
            await process.wait()
            return HarnessOutcome(f"claude timed out after {self.timeout}s", succeeded=False,
                                  actions=tuple(actions))  # fmt: skip

        if not result:
            assert process.stderr is not None
            err = (await process.stderr.read()).decode(errors="replace")[-1_500:]
            return HarnessOutcome(
                f"claude produced no result (exit {process.returncode}): {err}",
                succeeded=False,
                actions=tuple(actions),
            )

        answer, confidence, sources = parse_evidence(str(result.get("result", "")))
        evidence = list(sources)
        if result.get("total_cost_usd") is not None:
            evidence.append(Evidence(f"cost ${result['total_cost_usd']}", "claude-code"))
        denials = result.get("permission_denials") or []
        return HarnessOutcome(
            conclusion=answer[-6_000:],
            succeeded=process.returncode == 0 and not result.get("is_error"),
            evidence=tuple(evidence),
            risks=tuple(
                Risk(f"Claude Code was denied a tool: {d.get('tool_name', d)}", RiskLevel.LOW)
                if isinstance(d, dict)
                else Risk(f"Claude Code was denied a tool: {d}", RiskLevel.LOW)
                for d in denials
            ),
            confidence=confidence,
            uncertainty=None if sources or not self.evidence else "no sources were reported",
            actions=tuple(actions),
        )


def _prompt(task: HarnessTask) -> str:
    parts = []
    if task.objective and task.objective != task.instruction:
        parts.append(f"Team objective: {task.objective}")
    parts.append(task.instruction)
    for upstream in task.upstream:
        parts.append(f"From {upstream.petal} ({upstream.status}):\n{upstream.conclusion}")
    if task.feedback:
        parts.append(f"Your previous attempt was rejected:\n{task.feedback}")
    return "\n\n".join(parts)
