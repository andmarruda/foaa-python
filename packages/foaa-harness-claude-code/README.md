# foaa-harness-claude-code

Runs FOAA petals with [Claude Code](https://code.claude.com) (`claude -p`), on your Claude login.

- **Before:** the petal policy becomes `--allowedTools` / `--disallowedTools` with
  `--permission-mode dontAsk`; the petal persona and skills go in `--append-system-prompt`.
- **During:** every tool Claude Code uses is reported live (name only).
- **After:** the `foaa-evidence` block (sources, dates, confidence) becomes evidence; the cost too.

Policy tools are written `claude/<Tool>`: `claude/WebSearch`, `claude/Edit`, `claude/Bash(npm run *)`.

Options (`config.yaml` or the petal's `options:`): `model`, `timeout`, `max_turns`,
`env` (e.g. route through OpenRouter with `ANTHROPIC_BASE_URL`), `extra_args`, `binary`, `evidence`.
