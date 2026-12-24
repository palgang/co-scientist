# Contract: CLI changes

`co-scientist run plan` keeps `--model AGENT=PROFILE` (repeatable) and `--default-model PROFILE`.

- `--model safety=…` is refused (exit 1). **Behaviour change**: it was accepted before.
- `--default-model` no longer changes the safety agent's model. **Behaviour change** for
  configurations without `[agents.safety]`.
- With `CO_SCIENTIST_HOSTED_STORE` set, both options accept only models on that deployment's
  allow-list. `--default-model` counts as a choice for every assignable agent it changes.
  Without the variable, any chat profile of the configuration is accepted, as before.
- Catalogue models can be named by their model ID (`--model generation=gemini-4-neon`) when the
  configuration has a Vertex profile.
- Messages are those of [api.md](./api.md). Exit 1 for an unknown agent, an unknown or not allowed
  model, or safety; exit 5 for a missing capability or the region policy.
- The check runs before any model call. The plan stores the assignment in the workspace, as before.
