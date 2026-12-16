# Status

What Hearth reports about its [agents](../primitives/AGENT.md), to an operator or a script. Status is read-only.

## What passes

| Report | What it shows |
|---|---|
| Keeping | Whether anything is keeping the agents' main conversations running |
| Main conversation | Per agent, which it is, whether it is running and can be reached, and if not, why and when it is tried next |
| Problems | Per agent, what is wrong, since when, and whether its owner could be [told](../capabilities/TELL.md) |
| Beside it | Per agent, the other sessions that are running |
| Plugins | Per agent, each declared plugin and whether it loads, with the reason when it does not |
| Page | Per agent, where its [page](../primitives/PAGE.md) is, and whether it is too long to be shown whole |
| Wakes | Per agent, each [wake](../primitives/WAKE.md) that isn't done, with what it is waiting for |
| Turns nobody typed | Per agent, how many it has had today, and whether that is all it gets |
| Own time | Per agent, how often it is given [time of its own](../capabilities/GIVE-TIME.md), and when it last was |
| Recent turns | Per agent, when each ran, how it ended, and what began it |

## Invariants

- **Status reports. It never starts anything, raises a wake, or changes anything.**
- **Whatever Hearth is holding back or can't do, it says why.**
- Status never shows prompt text, reply text, a wake's note or what is on a page.
- An agent whose manifest could not be read is listed with the reason, never left out. So is one that is no longer registered but still has wakes.
- Status works whether or not a keeper is running.
