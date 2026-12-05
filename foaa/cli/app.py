"""``foaa``: configure once, run a flower from any folder (spec 002).

    foaa run <flower|path> "<objective>" [--workdir DIR] [--json] [--out FILE]
    foaa validate <flower|path>
    foaa flowers
    foaa harnesses

Exit status: 0 completed, 2 escalated (needs the gardener), 1 invalid input.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from foaa.cli import registry
from foaa.cli.config import (
    Config,
    find_flower,
    foaa_home,
    list_flowers,
    load_config,
    read_data_file,
)
from foaa.cli.render import LiveRenderer
from foaa.common import FoaaError
from foaa.edd import InMemoryEventBus
from foaa.flowers.anther import Anther
from foaa.flowers.common import FlowerDecision
from foaa.seed import Seed

EXIT_OK, EXIT_INVALID, EXIT_ESCALATED = 0, 1, 2


def run() -> None:
    sys.exit(main())


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except (FoaaError, LookupError, OSError, ValueError) as error:
        print(f"foaa: {error}", file=sys.stderr)
        return EXIT_INVALID


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="foaa", description="Govern, coordinate and observe the agents you already use."
    )
    commands = parser.add_subparsers(required=True, metavar="command")

    run_cmd = commands.add_parser("run", help="run a flower on an objective")
    run_cmd.add_argument("flower", help="name in ./.foaa or $FOAA_HOME/flowers, or a path")
    run_cmd.add_argument("objective", help="what the flower must deliver")
    run_cmd.add_argument("--workdir", type=Path, help="where agents work (default: current folder)")
    run_cmd.add_argument("--json", action="store_true", help="print the decision as JSON only")
    run_cmd.add_argument("--out", type=Path, help="also write the decision as markdown")
    run_cmd.add_argument("--quiet", action="store_true", help="no live view")
    run_cmd.add_argument("--no-color", action="store_true")
    run_cmd.set_defaults(handler=_run)

    validate = commands.add_parser("validate", help="check a flower without running any agent")
    validate.add_argument("flower")
    validate.set_defaults(handler=_validate)

    flowers = commands.add_parser("flowers", help="list flowers in ./.foaa and the catalog")
    flowers.set_defaults(handler=_flowers)

    harnesses = commands.add_parser("harnesses", help="list installed and configured harnesses")
    harnesses.set_defaults(handler=_harnesses)
    return parser


def _grow(flower_ref: str, workdir: Path, config: Config, **kwargs: Any) -> tuple[Anther, Path]:
    path = find_flower(flower_ref)
    seed = Seed(read_data_file(path), base_dir=path.parent)
    center = seed.grow(
        harnesses=registry.build_harnesses(config, workdir=workdir),
        models=registry.build_models(config),
        workdir=workdir,
        **kwargs,
    )
    return center, path


def _run(args: argparse.Namespace) -> int:
    workdir = (args.workdir or Path.cwd()).resolve()
    config = load_config()
    bus = InMemoryEventBus()
    center, _ = _grow(args.flower, workdir, config, bus=bus)
    live = not (args.json or args.quiet)
    color = live and not args.no_color and sys.stdout.isatty() and "NO_COLOR" not in os.environ
    renderer = LiveRenderer(sys.stdout, color=color)
    if live:
        renderer.header(center.name, args.objective, str(workdir))
        bus.subscribe("*", renderer)

    decision = asyncio.run(center.handle(args.objective))

    if live:
        renderer.footer(decision)
    if args.json:
        print(json.dumps(decision_to_dict(decision), ensure_ascii=False, indent=2))
    if args.out:
        args.out.write_text(decision_to_markdown(decision, args.objective), encoding="utf-8")
    return EXIT_OK if decision.status.value == "completed" else EXIT_ESCALATED


def _validate(args: argparse.Namespace) -> int:
    path = find_flower(args.flower)
    _grow(str(path), Path.cwd(), load_config())
    print(f"✔ {path} is valid")
    return EXIT_OK


def _flowers(args: argparse.Namespace) -> int:
    found = list_flowers()
    if not found:
        print(f"no flowers yet. Put one in ./.foaa/ or {foaa_home() / 'flowers'}/")
    for name, path in found:
        print(f"{name:<24} {path}")
    return EXIT_OK


def _harnesses(args: argparse.Namespace) -> int:
    config = load_config()
    plugins = registry.discover_plugins()
    if not plugins and not config.harnesses:
        print("no harness installed. Try: uv tool install foaa --with foaa-harness-claude-code")
    for name in sorted(plugins):
        print(f"{name:<16} plugin")
    for name, entry in sorted(config.harnesses.items()):
        target = f"plugin {entry.plugin}" if entry.plugin else "command " + " ".join(entry.command)
        print(f"{name:<16} alias → {target}")
    return EXIT_OK


# -- decision output ------------------------------------------------------------------------------


def decision_to_dict(decision: FlowerDecision) -> dict[str, Any]:
    return {
        "status": decision.status.value,
        "rounds": decision.rounds,
        "confidence": decision.confidence,
        "risk_level": decision.risk_level.value,
        "requires_review": decision.requires_review,
        "escalation_reason": decision.escalation_reason,
        "summary": decision.summary,
        "results": [
            {
                "petal": r.petal,
                "status": r.status.value,
                "conclusion": r.conclusion,
                "confidence": r.confidence,
                "evidence": [{"claim": e.claim, "source": e.source} for e in r.evidence],
                "risks": [{"description": k.description, "level": k.level.value} for k in r.risks],
                "actions": list(r.actions),
            }
            for r in decision.results
        ],
    }


def decision_to_markdown(decision: FlowerDecision, objective: str) -> str:
    lines = [
        f"# {objective}",
        "",
        f"**Status:** {decision.status.value} · **rounds:** {decision.rounds} · "
        f"**risk:** {decision.risk_level.value}",
    ]
    if decision.escalation_reason:
        lines += ["", f"**Escalated:** {decision.escalation_reason}"]
    lines += ["", decision.summary, ""]
    sources = [(r.petal, e) for r in decision.results for e in r.evidence if e.source]
    if sources:
        lines += ["## Sources", ""]
        lines += [f"- [{petal}] {e.claim} — {e.source}" for petal, e in sources]
    return "\n".join(lines) + "\n"
