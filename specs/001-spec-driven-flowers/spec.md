# Feature Specification: Spec-driven flowers, reusable agent files, and a seeder agent

**Feature Branch**: `001-spec-driven-flowers`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "Spec-driven flowers and a seeder agent. (1) A flower can receive a specification (Spec Kit spec.md: user stories + acceptance criteria) as its objective instead of a one-line text; petals receive the spec; the center completes only when every acceptance criterion is linked to evidence (spec-conformance reinference); a gardener review gate can approve the spec before implementation. (2) Agent definitions can be reusable files: besides prompt_file, a petal can reference an agent file (markdown with frontmatter: description, effort, skills, policy; body = persona) so the same agent is shared across flowers. (3) A global seeder agent turns a feature description or a spec into a valid flower.yaml: it is itself a FOAA flower (a harness petal writes the seed, a validation command checks it, the repair loop feeds validation errors back), and the generated seed requires gardener approval before it runs."

## User Scenarios & Testing *(mandatory)*

Actors: the **flower author** (defines agents and flowers), the **gardener** (the human who approves
specs and seeds), and the **agents** (center, petals, seeder) that run under governance.

### User Story 1 - A flower delivers a spec, not a sentence (Priority: P1)

A flower author hands a flower a specification (user stories and numbered acceptance criteria)
instead of a one-line objective. Every petal works with the same spec. The flower only reports
the work as done when each acceptance criterion has evidence behind it; otherwise it says exactly
which criteria are still unproven.

**Why this priority**: it is the core of spec-driven development inside FOAA and the strongest
form of "evidence instead of trust": done means "every criterion is proven", not "the build passed".

**Independent Test**: give a simulated flower a spec with three criteria where the petals prove
only two; the decision must be escalated naming the third. Prove all three; it must complete.

**Acceptance Scenarios**:

1. **Given** a spec with acceptance criteria AC-1..AC-3, **When** the flower runs, **Then** every petal receives the full spec and the list of criteria.
2. **Given** petals whose results prove AC-1 and AC-2 only, **When** the center reasons again, **Then** the decision is not completed and names AC-3 as unproven.
3. **Given** an unproven criterion and rounds remaining, **When** the center reasons again, **Then** the responsible petal gets feedback naming the missing criterion and works again.
4. **Given** every criterion proven, **When** the center reasons again, **Then** the decision completes and lists, for each criterion, the evidence that proves it.

---

### User Story 2 - The gardener approves the spec before any work (Priority: P1)

A flower author can require that a person approve the spec before any petal starts. If the
gardener rejects it, nothing runs and the decision says why.

**Why this priority**: a wrong spec is the most expensive mistake; this is where human review pays off most.

**Independent Test**: run a flower with spec approval required and a gate that rejects; no petal may run.

**Acceptance Scenarios**:

1. **Given** spec approval is required, **When** the gardener approves, **Then** the flower proceeds normally.
2. **Given** spec approval is required, **When** the gardener rejects or no gardener is configured, **Then** no petal runs and the decision is escalated with the reason.
3. **Given** approval is not required, **When** the flower runs, **Then** no approval is requested.

---

### User Story 3 - Agents defined once, reused across flowers (Priority: P2)

A flower author writes an agent once, in a single file holding its description, effort, skills,
policy, and persona, and references it from any number of flowers. A flower may override parts of
the definition locally without editing the shared file.

**Why this priority**: it turns agents into reusable, reviewable assets, the basis for a catalogue of agents in a software factory.

**Independent Test**: two flowers reference the same agent file; both petals behave with the same persona and policy, and a local override in one flower does not affect the other.

**Acceptance Scenarios**:

1. **Given** an agent file, **When** a petal references it, **Then** the petal gets the file's description, effort, skills, policy, and persona.
2. **Given** a petal that references an agent file and sets its own effort, **When** the flower grows, **Then** the local value wins for that flower only.
3. **Given** a reference to a missing or malformed agent file, **When** the flower is loaded, **Then** loading fails before anything runs, naming the file and the problem.

---

### User Story 4 - A seeder agent turns a feature into a flower (Priority: P2)

A flower author gives the seeder a feature description or a spec. The seeder proposes a complete,
valid flower definition. The definition is checked automatically; validation errors go back to the
seeder until it is valid or the attempts run out. The gardener reviews the proposed flower and must
approve it before it can run.

**Why this priority**: it removes the hardest step for new users (writing the flower) and is FOAA orchestrating its own setup.

**Independent Test**: with a simulated seeder whose first proposal is invalid and second is valid, the result must be the valid definition after one repair, pending gardener approval.

**Acceptance Scenarios**:

1. **Given** a feature description, **When** the seeder runs, **Then** it produces a flower definition that loads without errors.
2. **Given** a first proposal with errors, **When** it is validated, **Then** the exact errors are sent back to the seeder and it tries again.
3. **Given** a proposal still invalid after the allowed attempts, **When** attempts run out, **Then** the seeder escalates with the last errors and nothing runs.
4. **Given** a valid proposal, **When** the gardener has not approved it, **Then** it is never executed.
5. **Given** a spec as input, **When** the seeder runs, **Then** the proposed flower uses spec-driven mode with that spec's criteria.

---

### User Story 5 - Validate a flower without running it (Priority: P3)

A flower author checks any flower definition from the command line and gets either "valid" or the
list of exact problems, without starting any agent.

**Why this priority**: needed by the seeder's repair loop and useful on its own (e.g., in CI).

**Independent Test**: validate a known-good and a known-bad definition; the exit status and messages match.

**Acceptance Scenarios**:

1. **Given** a valid definition, **When** it is validated, **Then** the result is success with no agent started.
2. **Given** an invalid definition, **When** it is validated, **Then** the result is failure and each problem names its exact location.

### Edge Cases

- A spec has no acceptance criteria: loading in spec-driven mode fails, saying criteria are required.
- Two criteria share the same identifier: loading fails, naming the duplicate.
- A petal claims evidence for a criterion that does not exist: the claim is ignored and reported as a low risk.
- A criterion is claimed only by an agent's own statement while it requires objective proof: it stays unproven.
- The seeder proposes a flower that references agents, skills, or prompts that do not exist: treated as a validation error and repaired.
- The seeder tries to grant itself or the proposed flower tools outside its own policy: the proposal is rejected by validation and flagged as a high risk.
- An agent file and the flower both define the persona: the flower's local value wins and the override is recorded.

## Requirements *(mandatory)*

### Functional Requirements

**Spec-driven flowers**

- **FR-001**: A flower MUST accept a specification as its objective: a Spec Kit spec file or criteria written inline in the flower definition.
- **FR-002**: The system MUST extract numbered acceptance criteria from a spec and reject a spec-driven run whose spec has none or repeats an identifier.
- **FR-003**: Every petal in a spec-driven run MUST receive the spec and the list of criteria.
- **FR-004**: Petal results MUST be able to declare which criteria their evidence proves.
- **FR-005**: The center MUST complete a spec-driven run only when every criterion is proven; otherwise it MUST send feedback naming the unproven criteria while rounds remain, then escalate naming them.
- **FR-006**: A criterion MUST be provable by objective evidence only (e.g., a verification command) when the spec marks it so; [NEEDS CLARIFICATION: Q1 below].
- **FR-007**: The final decision MUST list each criterion with the evidence that proves it (traceability).
- **FR-008**: A flower definition MUST be able to require gardener approval of the spec before any petal runs; rejection or a missing gardener MUST stop the run.

**Reusable agent files**

- **FR-009**: A petal MUST be able to reference an agent file holding description, effort, skills, policy, and persona; paths resolve relative to the file that references them.
- **FR-010**: Values set on the petal in the flower definition MUST override the agent file for that flower only.
- **FR-011**: A missing or malformed agent file MUST fail loading before anything runs, naming the file and the problem.
- **FR-012**: The persona MUST also be loadable from a separate file referenced by path (already available today and kept).

**Seeder and validation**

- **FR-013**: The system MUST offer a way to validate a flower definition without running any agent, reporting every problem with its exact location and a failure status.
- **FR-014**: A seeder MUST turn a feature description or a spec into a proposed flower definition; [NEEDS CLARIFICATION: Q2 below].
- **FR-015**: The seeder MUST itself run as a governed flower: its writer is a petal under policy, validation is objective evidence, and validation errors are fed back for repair within a bounded number of attempts.
- **FR-016**: A seeder-proposed flower MUST NOT run until the gardener approves it; the approval MUST be recorded as an event.
- **FR-017**: A proposed flower MUST NOT grant any agent capabilities beyond a ceiling set by the flower author for the seeder; exceeding it is a validation error and a high risk.
- **FR-018**: All of the above MUST emit observable events consistent with existing ones (spec received, criteria proven or unproven, approval requested and resolved, seed proposed and validated).

### Key Entities

- **Specification**: user stories and acceptance criteria that a flower must satisfy; has a source (file or inline).
- **Acceptance criterion**: an identified, testable statement; may require objective proof.
- **Criterion evidence**: the link between a criterion and the evidence that proves it (who, what, source).
- **Agent file**: a reusable agent definition (description, effort, skills, policy, persona).
- **Seed proposal**: a flower definition produced by the seeder, with its validation result and approval status.
- **Capability ceiling**: the maximum tools and commands a seeder may grant in a proposal.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In simulated runs, 100% of spec-driven decisions marked complete have evidence for every criterion, and 100% of runs with an unproven criterion name it in the decision.
- **SC-002**: A flower author can define an agent once and reuse it in a second flower by adding a single reference line.
- **SC-003**: A new user goes from a one-paragraph feature description to an approved, valid flower in under 5 minutes, without writing the definition by hand.
- **SC-004**: In simulated runs, a seeder proposal with validation errors becomes valid within the allowed attempts in the repair scenario, and no unapproved proposal is ever executed.
- **SC-005**: Validation reports every problem with its exact location; an invalid definition is never reported as valid.

## Assumptions

- The spec format is Spec Kit's (`spec.md` with "Acceptance Scenarios" and/or `FR-`/`SC-` identifiers); inline criteria in the flower definition are an alternative for small flowers.
- Gardener approval reuses the existing review gate mechanism; a command-line yes/no prompt is the default for local runs.
- The seeder's writer runs on any registered harness (Claude Code by default), like any other petal.
- Generated flower definitions are written as files the author can read and edit before approving.
- Real harness adapters remain in examples for now; packaging them as optional extras is out of scope.
- Distributed execution, bees, and durable state are out of scope for this feature.

## Clarifications needed

### Q1: What counts as proof of an acceptance criterion?

**Context**: FR-006: "A criterion MUST be provable by objective evidence only when the spec marks it so."

| Option | Answer | Implications |
|--------|--------|--------------|
| A | Any petal may claim a criterion; claims from agents count unless the criterion is marked "objective" | Flexible; agent claims are trusted by default, objective proof is opt-in per criterion |
| B | Only objective evidence (a command that passed) counts for every criterion | Strongest guarantee; every criterion needs a test or check, more setup per spec |
| C | Agent claims count but must be confirmed by a reviewer petal; objective proof is opt-in | Middle ground; adds a review step to every spec-driven flower |

### Q2: What does the seeder generate?

**Context**: FR-014: "A seeder MUST turn a feature description or a spec into a proposed flower definition."

| Option | Answer | Implications |
|--------|--------|--------------|
| A | Only `flower.yaml`, reusing existing agent files, prompts, and skills | Simplest and safest; needs an agent catalogue to exist first |
| B | `flower.yaml` plus new agent files and prompts when none fit | Fully self-service; more to review before approval |
| C | `flower.yaml` plus a spec (when given only a description) | Brings spec-driven to every flower; the gardener approves spec and flower together |
