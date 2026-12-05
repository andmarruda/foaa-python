# foaa-harness-opencode

Runs FOAA petals with [OpenCode](https://opencode.ai) (`opencode run`), on any provider OpenCode
supports: OpenRouter, Fireworks, and more. Set the model with the `model` option, e.g.
`openrouter/deepseek/deepseek-chat`.

`opencode run` approves its own tools and does not report them, so FOAA cannot audit its actions:
pair these petals with objective verifiers (command petals) or use them for read-only work.

Options: `model`, `timeout`, `env`, `extra_args`, `binary`.
