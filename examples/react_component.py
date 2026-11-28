"""Run locally: a coding agent writes a React component, `npm run build` verifies, FOAA governs.

    coder (Claude Code or OpenCode)  ->  build (npm run build)  ->  repair loop if red

Setup (once):

    npm create vite@latest react-demo -- --template react-ts
    cd react-demo && npm install && cd ..

Run with Claude Code on your Claude subscription (log in once with `claude`, then):

    uv run python examples/react_component.py ./react-demo

Or with OpenCode:

    uv run python examples/react_component.py ./react-demo --harness opencode

The center needs no model: planning and reinference are deterministic.

Governance (ADR 0006):
* Claude Code: the petal policy becomes `--allowedTools` with `--permission-mode dontAsk`
  (before), and every tool call in the `stream-json` output is audited (after).
* OpenCode: `opencode run` approves its own tools and reports nothing, so only the build
  petal guards the result. Run either one on a throwaway project or a git branch.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from foaa import (
    Anther,
    CommandPetal,
    Evidence,
    HarnessAction,
    HarnessOutcome,
    HarnessPetal,
    HarnessPort,
    HarnessTask,
    InMemoryEventBus,
    Policy,
    RepairLoopReinference,
    Risk,
    RiskLevel,
    StaticPlanning,
    Step,
    SubprocessRunner,
)

OBJECTIVE = (
    "Create src/components/Counter.tsx: a typed React component with a label prop, "
    "+ and - buttons and the current count. Render it in src/App.tsx. "
    "Keep it simple and make sure `npm run build` passes."
)

READ_ONLY_TOOLS = {"Read", "Glob", "Grep", "LS"}


def _prompt(task: HarnessTask) -> str:
    parts = [task.instruction]
    if task.objective and task.objective != task.instruction:
        parts.insert(0, f"Team objective: {task.objective}")
    if task.feedback:
        parts.append(f"Your previous attempt was rejected:\n{task.feedback}")
    if task.permissions.restricted:
        parts.append("Never touch: " + ", ".join(task.permissions.restricted))
    return "\n\n".join(parts)


async def _run(command: list[str], cwd: Path, timeout: float) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *command, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except TimeoutError:
        process.kill()
        await process.wait()
        return -1, f"timed out after {timeout}s"
    code = process.returncode if process.returncode is not None else -1
    return code, stdout.decode(errors="replace") or stderr.decode(errors="replace")


class ClaudeCodeHarness:
    """A HarnessPort over `claude -p`, using your Claude login (not --bare, which needs a key).

    Policy tools are written as ``claude/<Tool>`` (``claude/Edit``, ``claude/Bash(npm *)``).
    """

    def __init__(self, cwd: Path, *, model: str | None = None, timeout: float = 900) -> None:
        self.cwd = cwd
        self.model = model
        self.timeout = timeout

    async def execute(self, task: HarnessTask) -> HarnessOutcome:
        allowed = [
            t.removeprefix("claude/") for t in task.permissions.tools if t.startswith("claude/")
        ]
        command = [
            "claude",
            "-p",
            _prompt(task),
            "--output-format",
            "stream-json",
            "--verbose",
            "--permission-mode",
            "dontAsk",
            "--max-turns",
            str(task.permissions.max_steps * 4),
        ]
        if allowed:
            command += ["--allowedTools", ",".join(allowed)]
        if self.model:
            command += ["--model", self.model]
        code, output = await _run(command, self.cwd, self.timeout)

        actions: list[HarnessAction] = []
        result: dict[str, object] = {}
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "assistant":
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use":
                        name = str(block.get("name"))
                        actions.append(
                            HarnessAction(f"claude/{name}", read_only=name in READ_ONLY_TOOLS)
                        )
            elif event.get("type") == "result":
                result = event

        if not result:
            return HarnessOutcome(
                f"claude produced no result (exit {code}): {output[-1_000:]}", succeeded=False
            )
        raw_denials = result.get("permission_denials")
        denials = raw_denials if isinstance(raw_denials, list) else []
        cost = result.get("total_cost_usd")
        return HarnessOutcome(
            conclusion=str(result.get("result", ""))[-3_000:],
            succeeded=code == 0 and not result.get("is_error"),
            evidence=(Evidence(f"estimated cost ${cost}", "claude-code"),)
            if cost is not None
            else (),
            risks=tuple(
                Risk(f"Claude Code was denied a tool: {d}", RiskLevel.LOW) for d in denials
            ),
            actions=tuple(actions),
        )


class OpenCodeHarness:
    """A HarnessPort over the OpenCode CLI (`opencode run "<prompt>"`)."""

    def __init__(self, cwd: Path, *, model: str | None = None, timeout: float = 900) -> None:
        self.cwd = cwd
        self.model = model
        self.timeout = timeout

    async def execute(self, task: HarnessTask) -> HarnessOutcome:
        command = ["opencode", "run"] + (["--model", self.model] if self.model else [])
        code, output = await _run([*command, _prompt(task)], self.cwd, self.timeout)
        return HarnessOutcome(
            conclusion=output.strip()[-3_000:] or "(no output)",
            succeeded=code == 0,
            uncertainty="OpenCode does not report its tool calls; verified by the build petal",
        )


async def main(project: Path, harness_name: str, model: str | None) -> None:
    harness: HarnessPort
    if harness_name == "claude":
        harness = ClaudeCodeHarness(project, model=model)
        coder_policy = Policy.for_petal(
            "coder",
            tools={"claude/Read", "claude/Glob", "claude/Grep", "claude/Edit", "claude/Write"},
            restricted={"claude/Bash*", "claude/WebFetch*"},
        )
    else:
        harness = OpenCodeHarness(project, model=model)
        coder_policy = Policy.for_petal("coder", restricted={"*.env*", "node_modules/*"})

    bus = InMemoryEventBus()
    center = Anther(
        "frontend",
        petals=[
            HarnessPetal("coder", harness, description="writes React code", policy=coder_policy),
            CommandPetal(
                "build",
                SubprocessRunner(cwd=str(project)),
                ["npm", "run", "build"],
                policy=Policy.for_petal("build", tools={"command/npm"}),
            ),
        ],
        planning=StaticPlanning(
            [Step("coder", OBJECTIVE), Step("build", "Build the app", after=("coder",))]
        ),
        reinference=RepairLoopReinference({"build": "coder"}),
        max_rounds=3,
        bus=bus,
    )

    decision = await center.handle(OBJECTIVE)

    for event in bus.history:
        extra = event.payload.get("actions") or event.payload.get("action") or ""
        print(f"  {event.event_type:32} {event.attributes.get('agent.name', ''):10} {extra}")
    print(f"\nstatus: {decision.status.value} after {decision.rounds} round(s)")
    if decision.escalation_reason:
        print(f"escalated: {decision.escalation_reason}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path, help="path to a Vite React project")
    parser.add_argument("--harness", choices=["claude", "opencode"], default="claude")
    parser.add_argument("--model", help="e.g. sonnet / opus for Claude Code")
    args = parser.parse_args()
    asyncio.run(main(args.project.resolve(), args.harness, args.model))
