# An agent has a page it writes about itself, and every conversation starts with it

Supersedes "self" in the second bullet of [ADR-0014](0014-hearth-is-a-gateway-and-a-claude-code-plugin.md)'s Decision Outcome. The rest of that bullet, which takes memory, intentions, threads, the board, watch and move out of Hearth, remains in force.

## Context and Problem Statement

ADR-0014 left an agent's account of itself to the plugins it declares. An agent now lives in one conversation without end ([ADR-0027](0027-an-agent-lives-in-one-conversation-that-hearth-keeps-running.md)), which Claude Code compacts as it grows, so what the agent has come to care about is summarised away unless something shows it again. The owner asked for a file the agent writes about itself that every session starts with (2026-12-15). Where does it live, and how is it shown?

## Considered Options

* `CLAUDE.md` in the agent's configuration directory, which Claude Code already loads into every session
* A file of its own in the agent's directory, shown by a session-start hook
* Leave it to a memory plugin

## Decision Outcome

Chosen option: the second. That the page exists, who writes it and when it is shown are the owner's. The rest was decided by Claude.

* `CLAUDE.md` holds instructions to the agent. An agent whose configuration directory is a person's own would write about itself into that person's instructions.
* The page has a size limit, because Claude Code replaces a hook's output over 10,000 characters with a preview. It is shown by a hook of its own, so nothing else Hearth says at a session's start takes room from it.
* The agent may read and edit its page without Claude Code judging each edit.

### Consequences

* Good, because it needs no plugin, and reads the same in every session.
* Bad, because a short page holds little. A journal or a memory is still a plugin's job.

### Confirmation

[Page](../primitives/PAGE.md) holds the rules. Tests: a start and a compaction both show the page as it is at that moment, and Hearth never writes over one.
