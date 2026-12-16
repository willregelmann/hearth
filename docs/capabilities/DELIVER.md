# Deliver

Putting a [wake](../primitives/WAKE.md) in front of its [agent](../primitives/AGENT.md). When one is due, Hearth signals the running session it is for. The signal starts a turn, or joins the one under way, and what is due is shown in that turn.

What the agent does with a wake is the agent's judgment. That it is shown, and that it stays owed until a turn has finished with it, is fixed.

## Invariants

- **What is recorded as shown to a turn is what that turn was shown.**
- **A signal alone changes nothing: a wake that was signalled and not shown is still due.** A signal that comes when nothing is due starts no turn.
- **After a turn fails, nothing that is due is given another until a delay has passed, which doubles with each failure in a row, up to a cap.** The delay is the agent's as a whole, however much is due. A turn a person begins never waits for it.
- Everything due for a conversation is shown together, each wake whole. What doesn't fit in one turn is shown in the next.
- A turn is told each wake's source and note, whether it may have been shown before, and how late it is.
- **A note is marked as the words of whoever wrote it, the agent's own included, and as the same words each time it is shown.**
- A turn is told that its reply is seen only by someone who has the conversation open.
- An agent that has had its day's turns is not signalled. What is due stays due, and is shown when a turn is allowed again.
- Nothing waits silently: a wake that isn't done shows on [status](../interfaces/STATUS.md) with what it is waiting for.
