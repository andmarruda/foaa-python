"""Seed: the agentic definition of a flower as data (``flower.yaml``, JSON, TOML, or a dict).

A seed declares *who* the agents are (center and petals: persona, skills, policy, effort),
*how* they work together (plan, reinference), and nothing about *who executes*. Harnesses
and models are injected when the seed grows, so the same ``flower.yaml`` runs on Claude Code
today and another runtime tomorrow (ADR 0006).

Every error names the exact path of the bad value (``petals.coder.harness: ...``), because
a definition that fails late fails expensively.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from foaa.common import FoaaError, RiskLevel
from foaa.edd import EventBus
from foaa.flowers.anther import (
    Anther,
    ModelPlanning,
    ModelReinference,
    PlanningStrategy,
    ReinferenceStrategy,
    RepairLoopReinference,
    StaticPlanning,
    Step,
    ThresholdReinference,
)
from foaa.flowers.common import ModelPort, Skill
from foaa.flowers.petals import (
    CommandPetal,
    CommandRunner,
    HarnessPetal,
    HarnessPort,
    ModelPetal,
    PetalPort,
    SubprocessRunner,
)
from foaa.governance import Policy, ReviewGate

HarnessFactory = Callable[[dict[str, Any]], HarnessPort]

SEED_VERSION = 1
_POLICY_KEYS = {
    "skills",
    "rag_sources",
    "tools",
    "review_tools",
    "restricted",
    "read_only_tools_only",
    "max_steps",
    "max_tool_calls",
    "max_retrieved_documents",
}
_PETAL_KEYS = {
    "kind",
    "description",
    "prompt",
    "prompt_file",
    "skills",
    "policy",
    "effort",
    "harness",
    "options",
    "command",
    "model",
}


class SeedError(FoaaError):
    """A seed that cannot grow: the message starts with the path of the bad value."""


class Seed:
    """A flower definition that grows into an :class:`~foaa.flowers.anther.Anther`."""

    def __init__(self, data: Mapping[str, Any], *, base_dir: str | Path | None = None) -> None:
        if not isinstance(data, Mapping):
            raise SeedError("seed: expected a mapping at the top level")
        self.data = data
        self.base_dir = Path(base_dir) if base_dir is not None else Path.cwd()

    @classmethod
    def from_file(cls, path: str | Path) -> Seed:
        """Read ``.yaml``/``.yml`` (needs ``foaa[yaml]``), ``.json``, or ``.toml``."""
        file = Path(path)
        text = file.read_text(encoding="utf-8")
        suffix = file.suffix.lower()
        if suffix in {".yaml", ".yml"}:
            try:
                import yaml
            except ImportError as error:  # pragma: no cover - depends on the environment
                raise SeedError(f"{file.name}: YAML seeds need `pip install foaa[yaml]`") from error
            data = yaml.safe_load(text)
        elif suffix == ".json":
            data = json.loads(text)
        elif suffix == ".toml":
            data = tomllib.loads(text)
        else:
            raise SeedError(f"{file.name}: unsupported seed format {suffix!r}")
        return cls(data or {}, base_dir=file.parent)

    # -- growing -------------------------------------------------------------------------------

    def grow(
        self,
        *,
        harnesses: Mapping[str, HarnessFactory] | None = None,
        models: Mapping[str, ModelPort] | None = None,
        runner: CommandRunner | None = None,
        workdir: str | Path | None = None,
        bus: EventBus | None = None,
        review_gate: ReviewGate | None = None,
    ) -> Anther:
        """Build the center and its petals. Execution capabilities are injected here."""
        harnesses = dict(harnesses or {})
        models = dict(models or {})
        version = self.data.get("version", SEED_VERSION)
        if version != SEED_VERSION:
            raise SeedError(f"version: unsupported seed version {version!r}")
        name = _str(self.data, "flower", "flower", required=True)
        petal_specs = _mapping(self.data, "petals", "petals", required=True)
        if not petal_specs:
            raise SeedError("petals: a flower needs at least one petal")
        command_runner = runner or SubprocessRunner(
            cwd=str(workdir) if workdir is not None else None
        )

        petals = [
            self._petal(
                str(petal_name), spec, f"petals.{petal_name}", harnesses, models, command_runner
            )
            for petal_name, spec in petal_specs.items()
        ]
        known = {p.name for p in petals}

        center = _mapping(self.data, "center", "center")
        model_name = _str(center, "model", "center.model")
        center_model = _lookup(models, model_name, "center.model", "model") if model_name else None
        return Anther(
            name,
            center_model,
            petals=petals,
            prompt=self._prompt(center, "center"),
            skills=self._skills(center, "center"),
            policy=_policy(center, "center", f"{name}-center", center=True),
            planning=_planning(
                center.get("planning", "model"),
                "center.planning",
                known,
                has_model=bool(center_model),
            ),
            # Without a model, the center reasons with deterministic rules by default.
            reinference=_reinference(
                center.get("reinference", "model" if center_model else "threshold"),
                "center.reinference",
                known,
            ),
            max_rounds=_int(center, "max_rounds", "center.max_rounds", default=3),
            bus=bus,
            review_gate=review_gate,
        )

    def _petal(
        self,
        name: str,
        spec: Any,
        path: str,
        harnesses: Mapping[str, HarnessFactory],
        models: Mapping[str, ModelPort],
        runner: CommandRunner,
    ) -> PetalPort:
        if not isinstance(spec, Mapping):
            raise SeedError(f"{path}: expected a mapping")
        _known_keys(spec, _PETAL_KEYS, path)
        kind = _str(spec, "kind", f"{path}.kind", default="harness")
        description = _str(spec, "description", f"{path}.description", default="")
        policy = _policy(spec, path, name)

        if kind == "harness":
            harness_name = _str(spec, "harness", f"{path}.harness", required=True)
            factory = _lookup(harnesses, harness_name, f"{path}.harness", "harness")
            options = _mapping(spec, "options", f"{path}.options")
            return HarnessPetal(
                name,
                factory(dict(options)),
                description=description,
                prompt=self._prompt(spec, path),
                skills=self._skills(spec, path),
                policy=policy,
                effort=_str(spec, "effort", f"{path}.effort", default="medium"),
            )
        if kind == "command":
            command = spec.get("command")
            if not command:
                raise SeedError(f"{path}.command: required for a command petal")
            if not isinstance(command, Sequence) or isinstance(command, str):
                raise SeedError(f"{path}.command: expected a list such as [npm, run, build]")
            return CommandPetal(
                name,
                runner,
                [str(part) for part in command],
                description=description,
                policy=policy,
            )
        if kind == "model":
            model_name = _str(spec, "model", f"{path}.model", required=True)
            return ModelPetal(
                name,
                _lookup(models, model_name, f"{path}.model", "model"),
                description=description,
                prompt=self._prompt(spec, path),
                skills=self._skills(spec, path),
                policy=policy,
            )
        raise SeedError(f"{path}.kind: expected harness, command, or model, got {kind!r}")

    def _prompt(self, spec: Mapping[str, Any], path: str) -> str:
        prompt = _str(spec, "prompt", f"{path}.prompt", default="")
        prompt_file = _str(spec, "prompt_file", f"{path}.prompt_file")
        if prompt and prompt_file:
            raise SeedError(f"{path}: use prompt or prompt_file, not both")
        if prompt_file:
            file = self.base_dir / prompt_file
            if not file.is_file():
                raise SeedError(f"{path}.prompt_file: {prompt_file} not found")
            return file.read_text(encoding="utf-8").strip()
        return prompt.strip()

    def _skills(self, spec: Mapping[str, Any], path: str) -> list[Skill]:
        skills: list[Skill] = []
        for index, entry in enumerate(_list(spec, "skills", f"{path}.skills")):
            file = self.base_dir / str(entry)
            if not file.is_file():
                raise SeedError(f"{path}.skills[{index}]: {entry} not found")
            skills.append(Skill.from_markdown(file))
        return skills


# -- strategies ----------------------------------------------------------------------------------


def _planning(spec: Any, path: str, petals: set[str], *, has_model: bool) -> PlanningStrategy:
    if spec == "model":
        if not has_model:
            raise SeedError(f"{path}: steps are required when the center has no model")
        return ModelPlanning()
    if not isinstance(spec, Mapping) or "steps" not in spec:
        raise SeedError(f"{path}: expected 'model' or a mapping with steps")
    steps: list[Step] = []
    for index, step in enumerate(_list(spec, "steps", f"{path}.steps")):
        where = f"{path}.steps[{index}]"
        if not isinstance(step, Mapping):
            raise SeedError(f"{where}: expected a mapping with a petal")
        petal = _str(step, "petal", f"{where}.petal", required=True)
        if petal not in petals:
            raise SeedError(f"{where}.petal: unknown petal {petal!r}; known: {sorted(petals)}")
        after = [str(a) for a in _list(step, "after", f"{where}.after")]
        for dependency in after:
            if dependency not in petals:
                raise SeedError(f"{where}.after: unknown petal {dependency!r}")
        steps.append(
            Step(
                petal,
                _str(step, "instruction", f"{where}.instruction", default="{objective}"),
                after=tuple(after),
            )
        )
    if not steps:
        raise SeedError(f"{path}.steps: a plan needs at least one step")
    return StaticPlanning(steps)


def _reinference(spec: Any, path: str, petals: set[str]) -> ReinferenceStrategy:
    if spec == "model":
        return ModelReinference()
    if spec == "threshold":
        spec = {}
    if not isinstance(spec, Mapping):
        raise SeedError(f"{path}: expected 'model', 'threshold', or a mapping")
    _known_keys(spec, {"repair", "escalate_at", "min_confidence"}, path)
    level = _str(spec, "escalate_at", f"{path}.escalate_at", default="high")
    try:
        escalate_at = RiskLevel(level)
    except ValueError as error:
        raise SeedError(f"{path}.escalate_at: unknown risk level {level!r}") from error
    threshold = ThresholdReinference(
        escalate_at=escalate_at,
        min_confidence=float(spec.get("min_confidence", 0.0)),
    )
    repair = _mapping(spec, "repair", f"{path}.repair")
    if not repair:
        return threshold
    for verifier, fixer in repair.items():
        for petal in (verifier, fixer):
            if petal not in petals:
                raise SeedError(f"{path}.repair: unknown petal {petal!r}; known: {sorted(petals)}")
    return RepairLoopReinference({str(k): str(v) for k, v in repair.items()}, fallback=threshold)


def _policy(spec: Mapping[str, Any], path: str, name: str, *, center: bool = False) -> Policy:
    raw = spec.get("policy")
    if raw is None:
        return (
            Policy.for_center(f"{name}-default") if center else Policy.for_petal(f"{name}-default")
        )
    if not isinstance(raw, Mapping):
        raise SeedError(f"{path}.policy: expected a mapping")
    _known_keys(raw, _POLICY_KEYS, f"{path}.policy")
    values: dict[str, Any] = {key: raw[key] for key in raw}
    for key in ("skills", "rag_sources", "tools", "review_tools", "restricted"):
        if key in values:
            values[key] = [str(v) for v in _list(raw, key, f"{path}.policy.{key}")]
    if center:
        return Policy.for_center(f"{name}-policy", **values)
    try:
        return Policy.for_petal(f"{name}-policy", **values)
    except (TypeError, ValueError) as error:
        raise SeedError(f"{path}.policy: {error}") from error


# -- small typed readers ------------------------------------------------------------------------


def _known_keys(spec: Mapping[str, Any], allowed: set[str], path: str) -> None:
    for key in spec:
        if key not in allowed:
            raise SeedError(f"{path}: unknown key {key!r}; allowed: {sorted(allowed)}")


def _lookup(registry: Mapping[str, Any], key: str, path: str, what: str) -> Any:
    if key not in registry:
        raise SeedError(f"{path}: unknown {what} {key!r}; registered: {sorted(registry)}")
    return registry[key]


def _str(
    spec: Mapping[str, Any],
    key: str,
    path: str,
    *,
    required: bool = False,
    default: str | None = None,
) -> str:
    value = spec.get(key)
    if value is None:
        if required:
            raise SeedError(f"{path}: required")
        return default if default is not None else ""
    if not isinstance(value, str):
        raise SeedError(f"{path}: expected text, got {type(value).__name__}")
    return value


def _int(spec: Mapping[str, Any], key: str, path: str, *, default: int) -> int:
    value = spec.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool):
        raise SeedError(f"{path}: expected an integer")
    return value


def _mapping(
    spec: Mapping[str, Any], key: str, path: str, *, required: bool = False
) -> Mapping[str, Any]:
    value = spec.get(key)
    if value is None:
        if required:
            raise SeedError(f"{path}: required")
        return {}
    if not isinstance(value, Mapping):
        raise SeedError(f"{path}: expected a mapping")
    return value


def _list(spec: Mapping[str, Any], key: str, path: str) -> list[Any]:
    value = spec.get(key)
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise SeedError(f"{path}: expected a list")
    return list(value)
