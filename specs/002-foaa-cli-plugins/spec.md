# Feature Specification: FOAA as an installed tool (CLI, config, harness plugins)

**Feature Branch**: `002-foaa-cli-plugins`
**Created**: 2026-12-05
**Status**: Approved (gardener: Anderson, 2026-12-05 chat)
**Input**: "Harnesses are not FOAA's responsibility. Running should be: configure and run, from anywhere.
Default plugins: Claude Code, OpenCode; OpenRouter and Fireworks as model providers. Monorepo now,
separate repos when the contract stabilizes."

## User Scenarios & Testing

### User Story 1 - Configure once, run a flower from any folder (P1)
An author installs FOAA once and runs `foaa run <flower> "<objective>"` from any directory. The
flower is found by path, in the current project (`./.foaa/`), or in the global catalog
(`~/.config/foaa/flowers/`). The work happens in the current folder (or `--workdir`).

**Acceptance Scenarios**
1. **Given** a flower in the global catalog, **When** the author runs it by name from any folder, **Then** it runs with that folder as workdir.
2. **Given** a name that matches nothing, **When** run, **Then** it fails listing every place searched.
3. **Given** a completed decision, **Then** exit status 0; escalated → 2; invalid flower → 1.
4. **Given** `--json`, **Then** the output is the decision as JSON (for CI and other systems).

### User Story 2 - Watch the agents work, live (P1)
While a flower runs, the terminal shows each petal starting, each tool it uses (name only, never
argument values), denials, and the decision. It is readable enough to record a video.

**Acceptance Scenarios**
1. **Given** a harness that reports tool use while running, **Then** each use appears as it happens, attributed to its petal.
2. **Given** a tool outside policy, **Then** the denial appears highlighted and the flower escalates.

### User Story 3 - Harnesses are plugins (P1)
FOAA ships no harness. Harnesses are plugins discovered after installation, or any executable that
speaks the stdio contract (task JSON in, outcome JSON out). Claude Code and OpenCode plugins live in
this repo as separate packages.

**Acceptance Scenarios**
1. **Given** an installed plugin, **When** a flower names it, **Then** it runs with no configuration.
2. **Given** a config entry with a command, **When** a flower names it, **Then** FOAA runs that executable through the stdio contract.
3. **Given** a config alias with options (e.g. a model), **Then** the plugin receives those options.
4. **Given** a harness name nobody provides, **Then** loading fails naming the registered harnesses.

### User Story 4 - Validate without running (P2)
`foaa validate <flower>` reports "valid" or every problem with its exact path, starting no agent.

### User Story 5 - Model providers by preset (P2)
A config can declare models with presets `openrouter`, `fireworks` (OpenAI-compatible) or
`anthropic`, keys read from environment variables, so a center can plan and reason with a model.

### User Story 6 - Research answers carry sources (P2)
The Claude Code plugin asks the agent for its sources and confidence in a structured block and turns
them into evidence, so research flowers can be checked.

### Edge Cases
- Config file absent: defaults apply (installed plugins by name, both flower locations).
- A configured model whose key is missing: error only when a flower uses it, naming the variable.
- stdio executable returns invalid JSON or a non-zero exit: the petal fails with the output tail.
- Core never imports a harness package (fitness function).

## Requirements
- **FR-001** CLI `foaa` with `run`, `validate`, `flowers`, `harnesses`; also `python -m foaa`.
- **FR-002** Flower lookup: explicit path → `./.foaa/<name>[.yaml|/flower.yaml]` → `$FOAA_HOME/flowers/<name>[.yaml|/flower.yaml]` (`FOAA_HOME` defaults to `~/.config/foaa`).
- **FR-003** Optional `$FOAA_HOME/config.yaml` with `harnesses`, `models`, `defaults`; strict keys.
- **FR-004** Plugins register factories under the `foaa.harnesses` entry-point group: `factory(options, workdir) -> HarnessPort`.
- **FR-005** Stdio contract: FOAA writes the task as JSON to stdin and reads an outcome JSON from stdout.
- **FR-006** Harnesses MAY report tool use while running; FOAA publishes it as `branch.tool.called` without argument values; the post-hoc audit still applies.
- **FR-007** Exit codes: 0 completed, 2 escalated, 1 invalid input/flower.
- **FR-008** Model presets: openrouter, fireworks (OpenAI-compatible), anthropic.
- **FR-009** Claude Code plugin parses a `foaa-evidence` JSON block (sources, confidence) into evidence.

## Success Criteria
- **SC-001** From a fresh install, a user runs a catalog flower from any folder with two commands.
- **SC-002** The same flower runs on another harness by changing one config line.
- **SC-003** 100% of tool uses reported by a harness appear live and in the trace.

## Assumptions
- Monorepo with packages under `packages/`; split into repos at contract v1.0.
- OpenCode reports no tool use in `run` mode; its `serve` API is investigated later.
