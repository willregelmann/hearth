## The Map

This project has a map in `docs/`: what it's for, what it's made of and what must always hold. Read `docs/README.md` before changing code, and work with the `develop-project` skill.

## Hearth is scaffolding, and is expected to phase itself out

Hearth exists because Claude Code lacks some of what persistent agents need: coming back as the same conversation after a restart, wakes that survive the session that set them, a manifest that provisions an agent, time of its own, and a cap on unprompted turns. It is not meant to be permanent.

Each of those is a gap in Claude Code, not a feature Hearth owns. When Claude Code ships a first-party version of one, that is a good outcome:

- Prefer the first-party feature and retire Hearth's own. Don't keep Hearth's version for its own sake, and don't build new Hearth features that duplicate where Claude Code is plainly heading.
- Before adding a feature, check whether Claude Code already offers it (docs, changelog). Native support today includes `CLAUDE_CONFIG_DIR` for per-agent config, `claude --bg` and agent view for background sessions, and session-scoped `/loop` and cron wakes. None of those survive a restart or are durable the way a Hearth wake is, which is why Hearth still exists.
- Keep Hearth small, as `docs/INTENT.md` says, so that removing a part is cheap. Record a retirement as a decision in `docs/decisions/`, like any other change to what Hearth is.
