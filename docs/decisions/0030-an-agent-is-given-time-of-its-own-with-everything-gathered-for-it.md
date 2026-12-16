# An agent is given time of its own, with everything gathered for it

## Context and Problem Statement

An agent acts only when a person or a wake begins a turn. The owner wants agents that also act when nobody asked (2026-12-15), and reports from earlier agents that what an agent was shown got used, and what it had to remember to look for didn't. How is such a turn begun, and what is in it?

## Considered Options

* A wake that repeats, set by the agent or the owner
* Claude Code's own recurring tasks
* A turn begun by Hearth's monitor when the conversation has been quiet, with its content gathered by the prompt hook

## Decision Outcome

Chosen option: the third. What is shown, the short prompt, the hours and that missed time is not made up are the owner's. The rest was decided by Claude.

* A wake stays owed until a turn has finished with it, which is the wrong promise here: time missed would be shown late.
* Claude Code's recurring tasks end after a set number of days, live in one session, and can't gather anything first.
* The interval is counted from when the session last came up or was last given time, whichever is later, so a machine that was off gives nothing extra when it returns.
* What the agent said at the end of its own time is kept in a file beside its page and shown the next time. The record of turns still holds no reply text.
* A command's output that is too long is cut at its start, at a line, because the newest entries matter most and come last. The room is shared evenly among the commands, so a long one can't crowd out the next. An entry of several lines can lose its beginning, and with it the mark of who said it.

### Consequences

* Good, because the same signal, hook and turn record serve wakes and own time.
* Bad, because each such turn costs tokens whether or not anything comes of it.

### Confirmation

[Give Time](../capabilities/GIVE-TIME.md) holds the rules, each with a test that fails when it is broken.
