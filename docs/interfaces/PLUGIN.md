# Plugin

Hearth's own Claude Code plugin, loaded into every session Hearth starts: each main [conversation](../primitives/CONVERSATION.md) and each session beside it. It needs no install step. On the other side is the agent in its session, and the person at the keyboard when there is one.

Its hooks tell Hearth which sessions are running and how their turns end, and tell the agent what it needs to know. Its monitor is how something due reaches a session that is idle.

## What passes

| Part | What it does |
|---|---|
| Session start | Records the session as running. Tells the agent who it is, which of its conversations this is, how to wait, what it may do, its pending [wakes](../primitives/WAKE.md), and its [page](../primitives/PAGE.md) |
| Session end | Records that the session has ended |
| Prompt | Records the turn and what began it, refuses one no person typed when the agent has had its turns for the day, and shows it what is due, or what is gathered for the agent's [own time](../capabilities/GIVE-TIME.md), when the prompt is Hearth's signal |
| Turn end | Records whether the turn finished, failed or was interrupted |
| Monitor | Records that the session can be reached. Signals it when something is due in it, or to see whether a long turn is still under way |
| Commands | Set a wake, show [status](STATUS.md), list the agents. Each runs the [operator's command](COMMANDS.md) of the same name |

## Invariants

- **Every session of an agent starts by showing the agent its own pending wakes, from all of its conversations, each with its note and when it is due.**
- **The agent is told, at the start of every session, to wait by setting a wake and ending its turn, never by holding a turn open.**
- The agent is told that a signal comes from Hearth, so that it doesn't take its own wakes for a stranger's.
- **A hook that goes wrong never blocks or fails a session, and what it failed to record stays owed.**
- The hooks and the monitor work whether or not a keeper is running.
- In a session that is not one of Hearth's agents, the plugin does nothing.
