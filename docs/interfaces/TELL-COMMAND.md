# Tell Command

The command an [agent's](../primitives/AGENT.md) manifest names for [telling](../capabilities/TELL.md) its owner. On the other side is a program of the owner's or a plugin's choosing.

## What passes

| Direction | What crosses |
|---|---|
| Out | On its standard input, the news in a sentence or two |
| Out | In its environment, which problem it is (`HEARTH_PROBLEM`: `down`, `signed-out`, `failing`, `limit` or `silent`), whether it `began` or is `over` (`HEARTH_PROBLEM_STATE`), and the agent's own environment |
| In | Whether it worked: zero, or anything else, with the reason on its standard error |

## Invariants

- The command can be run again with the same news after it failed, or if Hearth stopped while it ran.
- A command that doesn't finish is stopped, and counts as having failed.
