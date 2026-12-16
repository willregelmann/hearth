# An agent runs in auto mode unless its manifest names another, and what would ask a person is refused

Supersedes [ADR-0025](0025-an-agents-turns-are-permissive-unless-its-manifest-says-otherwise.md).

## Context and Problem Statement

ADR-0025 ran every turn with permission checks bypassed, because nobody is there to answer a prompt. An agent's main conversation is now a background session ([ADR-0027](0027-an-agent-lives-in-one-conversation-that-hearth-keeps-running.md)). Claude Code refuses to start one that bypasses permissions until a person has accepted that mode, and refuses it outright as root. An agent that also acts unasked needs some check on what it does. Which mode does it run in?

## Considered Options

* Bypass permissions, after the person accepts the mode once per configuration directory
* Auto mode, where Claude Code judges each action, with whatever would still prompt refused
* The default mode, with a list of allowed tools in each manifest

## Decision Outcome

Chosen option: the second. Decided by Claude, from the owner's request to pick the mode that enforces as much as Claude Code can for a session nobody is watching (2026-12-15). It is the combination Claude Code documents for unattended sessions.

* In the main conversation `denyInsteadOfPrompting` is on, so a turn never stops to wait for an answer. In a session a person opens beside it, prompts are asked as usual.
* Auto mode refused an agent's own `hearth wake` as "Undermining Oversight" in trials. Its own rules allow the scheduling tools wakes stand in for, so Hearth adds one sentence to its allow list, for that command alone, in the settings file written for the agent.
* The manifest can still name any mode Claude Code accepts, once: a manifest that also passes one in `claude_args` is refused.

### Consequences

* Good, because it needs nothing accepted by hand, and works as any user.
* Bad, because the judge is a model. It is a check on mistakes and on prompt injection, not a boundary. The boundary is still the OS user or the machine.
* Bad, because auto mode needs a model that supports it.

### Confirmation

[Agent](../primitives/AGENT.md): an agent never waits for a person to allow something.
