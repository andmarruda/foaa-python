"""OpenCode as a FOAA harness (spec 002)."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from foaa import HarnessOutcome, HarnessTask

__all__ = ["OpenCodeHarness", "create"]

_OPTIONS = {"model", "timeout", "env", "extra_args", "binary"}


def create(options: Mapping[str, Any], workdir: Path) -> OpenCodeHarness:
    """Entry point registered as ``opencode`` in ``foaa.harnesses``."""
    for key in options:
        if key not in _OPTIONS:
            raise ValueError(
                f"opencode harness: unknown option {key!r}; allowed: {sorted(_OPTIONS)}"
            )
    return OpenCodeHarness(workdir, **options)


class OpenCodeHarness:
    def __init__(
        self,
        workdir: Path,
        *,
        model: str | None = None,
        timeout: float = 1_800,
        env: Mapping[str, str] | None = None,
        extra_args: Sequence[str] = (),
        binary: str = "opencode",
    ) -> None:
        self.workdir = Path(workdir)
        self.model = model
        self.timeout = timeout
        self.env = {k: os.path.expandvars(str(v)) for k, v in (env or {}).items()}
        self.extra_args = list(extra_args)
        self.binary = binary

    async def execute(self, task: HarnessTask) -> HarnessOutcome:
        command = [self.binary, "run"] + (["--model", self.model] if self.model else [])
        command += [*self.extra_args, _prompt(task)]
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=self.workdir,
                env={**os.environ, **self.env},
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except FileNotFoundError:
            return HarnessOutcome(f"`{self.binary}` not found on PATH", succeeded=False)
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=self.timeout)
        except TimeoutError:
            process.kill()
            await process.wait()
            return HarnessOutcome(f"opencode timed out after {self.timeout}s", succeeded=False)
        text = stdout.decode(errors="replace").strip()
        return HarnessOutcome(
            conclusion=text[-6_000:] or "(no output)",
            succeeded=process.returncode == 0,
            uncertainty="OpenCode does not report its tool calls; verify with objective petals",
        )


def _prompt(task: HarnessTask) -> str:
    parts = [task.system_prompt] if task.system_prompt else []
    if task.objective and task.objective != task.instruction:
        parts.append(f"Team objective: {task.objective}")
    parts.append(task.instruction)
    for upstream in task.upstream:
        parts.append(f"From {upstream.petal} ({upstream.status}):\n{upstream.conclusion}")
    if task.feedback:
        parts.append(f"Your previous attempt was rejected:\n{task.feedback}")
    return "\n\n".join(parts)
