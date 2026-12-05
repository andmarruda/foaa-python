"""Live view of a flower at work: one line per meaningful event, readable on camera."""

from __future__ import annotations

import time
from typing import TextIO

from foaa.edd import EventEnvelope
from foaa.edd.events import types
from foaa.flowers.common import FlowerDecision

_COLORS = {
    "dim": "\033[2m",
    "bold": "\033[1m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "red": "\033[31m",
    "cyan": "\033[36m",
    "magenta": "\033[35m",
    "reset": "\033[0m",
}


class LiveRenderer:
    """Subscribe to ``"*"`` on the bus; prints as events happen."""

    def __init__(self, out: TextIO, *, color: bool = True) -> None:
        self.out = out
        self.color = color
        self.started = time.monotonic()
        self._task_started: dict[str, float] = {}
        self._width = 12

    def _c(self, name: str, text: str) -> str:
        return f"{_COLORS[name]}{text}{_COLORS['reset']}" if self.color else text

    def _line(self, icon: str, who: str, text: str) -> None:
        print(f"  {icon} {who:<{self._width}} {text}", file=self.out, flush=True)

    def header(self, flower: str, objective: str, workdir: str) -> None:
        print(self._c("bold", f"🌸 {flower}") + self._c("dim", f"  ·  {workdir}"), file=self.out)
        print(self._c("dim", f"   objective: {objective}"), file=self.out, flush=True)

    async def __call__(self, event: EventEnvelope) -> None:
        p = event.payload
        who = str(event.attributes.get("agent.name") or p.get("petal") or "center")
        self._width = max(self._width, len(who))
        kind = event.event_type
        if kind == types.PLAN_CREATED:
            steps = p.get("assignments") or []
            label = f"round {p['round']}: " if p.get("round") else ""
            self._line("🗺 ", "center", self._c("cyan", f"{label}plan with {len(steps)} task(s)"))
        elif kind == types.TASK_STARTED:
            self._task_started[str(p.get("task_id"))] = time.monotonic()
            self._line("▶ ", who, self._c("dim", "started"))
        elif kind == types.TOOL_CALLED:
            self._line("↳ ", who, self._c("magenta", str(p.get("tool"))))
        elif kind in (types.TASK_COMPLETED, types.TASK_FAILED):
            elapsed = time.monotonic() - self._task_started.pop(
                str(p.get("task_id")), time.monotonic()
            )
            ok = kind == types.TASK_COMPLETED
            details = [f"{elapsed:.1f}s"]
            if p.get("confidence") is not None:
                details.append(f"confidence {float(p['confidence']):.2f}")
            if p.get("evidence_count"):
                details.append(f"{p['evidence_count']} evidence")
            status = self._c("green", "completed") if ok else self._c("red", "failed")
            self._line(
                "✔ " if ok else "✖ ", who, f"{status}  " + self._c("dim", " · ".join(details))
            )
        elif kind == types.ACTION_DENIED:
            self._line("⛔", who, self._c("red", f"denied {p.get('action')}: {p.get('reason')}"))
        elif kind == types.REINFERENCE_COMPLETED:
            status = str(p.get("status"))
            color = {"complete": "green", "refine": "yellow", "escalate": "red"}.get(status, "dim")
            reason = f": {p['reason']}" if p.get("reason") else ""
            self._line("🧠", "center", self._c(color, f"{status}{reason}"))
        elif kind == types.REVIEW_REQUESTED:
            self._line("🧑‍🌾", "gardener", self._c("yellow", "review requested"))

    def footer(self, decision: FlowerDecision) -> None:
        total = time.monotonic() - self.started
        ok = decision.status.value == "completed"
        icon = "✅" if ok else "⚠️ "
        line = f"{icon} {decision.status.value} after {decision.rounds} round(s) · {total:.1f}s"
        print("", file=self.out)
        print(self._c("green" if ok else "yellow", self._c("bold", line)), file=self.out)
        if decision.escalation_reason:
            print(self._c("yellow", f"   reason: {decision.escalation_reason}"), file=self.out)
        print("", file=self.out)
        print(decision.summary, file=self.out, flush=True)
