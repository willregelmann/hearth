# Give Time

Giving an [agent](../primitives/AGENT.md) a turn in which nobody asked for anything. When its main [conversation](../primitives/CONVERSATION.md) has been quiet for a while, and the manifest's hours and interval allow it, the agent is given time of its own there.

What to do with it is the agent's judgment. That what it might need is in front of it is fixed: its [page](../primitives/PAGE.md) with its unfinished ideas, what it last did with such time, and whatever the commands its manifest names print. So a plugin can contribute without Hearth knowing it.

## Invariants

- **The agent is told that nobody asked for anything and that the time is its own, with what it could do with it, and that it can leave it.** What comes of it goes in a file of its own, and its page gets a line or two that say where.
- **What the turn is shown is gathered for it. The agent never has to remember to look.**
- Time is given only between the hours its manifest names, and never more often than it says.
- A conversation in use is not interrupted: time is given only after it has been quiet, and never in a turn that is under way. What is due comes first. After a turn fails it waits as [what is due](DELIVER.md) does.
- **However long the agent went without, it is given one such turn and then waits its interval again.** It isn't a [wake](../primitives/WAKE.md), and nothing is owed. The interval is counted from the last one it was given, so restarting it doesn't put the next one off.
- **What a command prints is shown as it is. When there is no room for all of it, its last whole lines are shown, and the agent is told how much was left out and how to see it.** So a command prints the newest last. One that fails or takes too long costs only its own part.
- An agent whose manifest gives it no time of its own is never begun on its own account.
