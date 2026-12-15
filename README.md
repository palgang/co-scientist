# Co-Scientist

An open implementation of a multi-agent AI research partner, based on Google DeepMind's
[Co-Scientist](https://deepmind.google/blog/co-scientist-a-multi-agent-ai-partner-to-accelerate-research/)
design (paper: Gottweis et al., *Towards an AI co-scientist*, arXiv:2502.18864). A supervisor
coordinates Generation, Reflection, Ranking, Proximity, Evolution and Meta-review agents that turn a
scientist's research goal into ranked, grounded, testable hypotheses. Each agent's model is configurable, across
hosted providers (Claude by default, OpenAI, Gemini) and self-hosted on-premises models.

## Spec-driven development

This repository uses [GitHub Spec Kit](https://github.com/github/spec-kit).

- Constitution: [`.specify/memory/constitution.md`](.specify/memory/constitution.md)
- Feature specs: [`specs/`](specs/), starting with
  [`001-hypothesis-engine`](specs/001-hypothesis-engine/spec.md)
- Claude Code skills: `/speckit-specify`, `/speckit-clarify`, `/speckit-plan`, `/speckit-tasks`,
  `/speckit-analyze`, `/speckit-implement` (in `.claude/skills/`)

Status: specification stage. Implementation follows
[`specs/001-hypothesis-engine/tasks.md`](specs/001-hypothesis-engine/tasks.md) once the spec is approved.
