# ADR 0007: the CLI builds model clients from config, in one adapter module

- **Status:** accepted
- **Date:** 2026-12-05
- **Context:** spec 002 (FOAA as an installed tool)

## Context

The library never imports provider SDKs: the user creates the client and passes it in. The
`foaa` command has no user code: models are declared in `config.yaml` (presets `openrouter`,
`fireworks`, `openai`, `anthropic`), so something must create the client.

## Decision

`foaa/adapters/factory.py::create_model` is the only module allowed to import provider SDKs. It
imports them lazily, behind the `foaa[openai]` / `foaa[anthropic]` extras, and only when a flower
actually uses that model. The fitness function lists it as the single explicit exception.

Harnesses stay out entirely: they are plugins (`foaa.harnesses` entry points) or stdio
executables, never imported by FOAA.

## Consequences

- The library keeps zero runtime dependencies and remains provider-agnostic.
- Adding a provider that speaks the OpenAI API is a preset (one line), not code.
- Any new exception to the provider rule needs its own ADR.
