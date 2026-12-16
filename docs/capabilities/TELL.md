# Tell

Telling the owner when an [agent](../primitives/AGENT.md) has stopped working, and when it works again. Hearth looks for what is wrong with each agent it [keeps](KEEP.md), and runs the command the agent's manifest names with the news. How the news reaches the owner is that command's affair.

What counts as a problem: the main [conversation](../primitives/CONVERSATION.md) can't be kept running, the sign-in has ended, several turns in a row have failed, the day's turns that nobody typed are used up, or no turn has finished for longer than the manifest allows.

## Invariants

- **Each problem is told once when it begins and once when it is over**, also when Hearth is restarted in between.
- **News that couldn't be told is kept and tried again, and shows on [status](../interfaces/STATUS.md) with the reason.**
- A failure that the next tries put right is not a problem.
- **The news says why, as Claude Code gave the reason.**
- The news never carries a prompt, a reply or a [wake's](../primitives/WAKE.md) note.
- A problem shows on status whether or not the manifest names a command.
- The command gets what it needs from Hearth alone, and never from the agent that has stopped.
