# Commands

What the operator, and the agents themselves, run. `agent` is for being with an agent, and `hearth` is for managing them. On the other side is a person at a terminal, a script, or an agent using its shell.

## What passes

| Command | What it does |
|---|---|
| Join an agent | Joins its main [conversation](../primitives/CONVERSATION.md), starting it or bringing it back first if it isn't running. Leaving doesn't stop it |
| Join here | Opens another session as the agent in the caller's folder, beside the main one |
| Join anew | Begins a new main conversation and joins it. The old one stays in Claude Code's history |
| Keep | [Keeps](../capabilities/KEEP.md) every agent's main conversation running, in the foreground |
| Add, remove, list | Registers an agent from a manifest, with what its [page](../primitives/PAGE.md) starts with, unregisters it, or lists the registered ones |
| Reload | Brings an agent's main conversation back with its manifest as it is now |
| Install | Installs an agent's declared plugins into its configuration directory, adding the marketplaces its manifest names first, and sets the options the manifest gives each |
| Wake | Raises a [wake](../primitives/WAKE.md), lists wakes, or cancels a pending one with a reason |
| Status | Shows [status](STATUS.md) for a person, or as JSON on request |

## Invariants

- **A session opened as an agent has the same configuration directory, environment, model and plugins as its main conversation.**
- **A wake is accepted whether or not anything is running, and the command says so only once it is persisted.** It says whether the wake was a duplicate.
- A wake an agent sets for itself is for the conversation it is in. Any other is for the agent's main one, unless the caller names another.
- A wake that can't be accepted is refused with the reason, never cut short or accepted in part.
- A command that can't complete says so and exits non-zero. It never reports success for something it did not do.
- Install reports each declared plugin it could not install or configure, and changes no plugin the manifest does not declare.
- No command needs more privilege than the user Hearth runs as.
