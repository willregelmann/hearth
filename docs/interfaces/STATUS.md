# Status

What Hearth reports about its [agents](../primitives/AGENT.md), to an operator or a script. Status is read-only.

## What passes

| Report | What it shows |
|---|---|
| Keeping | Whether anything is keeping the agents' main conversations running |
| Main conversation | Per agent, which it is, whether it is running and can be reached, and if not, why and when it is tried next |
| Beside it | Per agent, the other sessions that are running |
| Plugins | Per agent, each declared plugin and whether it loads, with the reason when it does not |
| Wakes | Per agent, each [wake](../primitives/WAKE.md) that isn't done, with what it is waiting for |
| Recent turns | Per agent, when each ran, how it ended, and what woke it |

## Invariants

- **Status reports. It never starts anything, raises a wake, or changes anything.**
- **Whatever Hearth is holding back or can't do, it says why.**
- Status never shows prompt text, reply text or a wake's note.
- An agent whose manifest could not be read is listed with the reason, never left out. So is one that is no longer registered but still has wakes.
- Status works whether or not a keeper is running.
