# An agent has a daily limit on turns nobody typed, and a list of what needs its owner's yes

The daily limit on turns nobody typed superseded by ADR-0033.

## Context and Problem Statement

An agent acts unasked, and wakes, own time, background work and messages from other sessions all begin turns. The owner wants a daily limit on turns nobody typed, and wants the agent told what it may do without asking and what needs a yes, with as much of that enforced as Claude Code can (2026-12-15). Where is the count kept, and how is the list enforced?

## Considered Options

* Count only what Hearth itself begins, or every turn no person typed
* Enforce the lists with permission rules, or through the rules auto mode's judge reads, or only tell the agent
* Give the judge both lists, or only what needs a yes

## Decision Outcome

* **Every turn no person typed counts, in all the agent's conversations.** Claude Code wraps its own events in tags a person's prompt doesn't have, and the prompt hook can refuse a turn before the model sees it. What joins a turn a person began isn't refused.
* **Claude Code's own scheduling tools are switched off for agents.** What they start looks typed, and their jobs are lost when the session is. Wakes take their place.
* **A turn that failed doesn't count.** Past a plan's limit every turn fails at once, and the day's turns would be gone before the plan's limit was lifted. What bounds failing turns is the [delay after each](../capabilities/DELIVER.md).
* **What Claude Code begins by itself can look typed**, such as its own "continue" after a plan's limit. Claude Code says who sent a prompt only in the transcript, once the prompt's hook has run. So such a turn isn't refused, and is counted when it ends.
* **A wake past the limit stays due**, and isn't signalled until the agent has turns again. The limit is a whole number in the manifest, with a default, because an agent with none could spend without end.
* **What needs a yes goes to auto mode's judge as blocks that only the person's own words clear.** Permission rules can't express it: they match commands, not what a command is for.
* **What the agent may do is only told to it.** An entry in the judge's allow list overrides Claude Code's own blocks, so "anything in its own repositories" would let through a force push. Decided by the owner's coordinating agent. The judge will therefore sometimes refuse something on that list.

The limit, the two lists and what is on them by default are the owner's. The rest, except where said, was decided by Claude.

### Consequences

* Good, because a loop between agents stops by itself, and nothing Hearth owes is lost to it.
* Bad, because what Claude Code itself had to say past the limit, such as that background work ended or that another session sent a message, is refused and not kept.
* Bad, because the enforcement is a model's judgment. It reads each action and not each intention, and it let a file be written in a temporary folder outside the working directory in a trial.

### Confirmation

[Agent](../primitives/AGENT.md) and [Deliver](../capabilities/DELIVER.md) hold the rules. Tests cover the count, the refusal and what stays owed. Trials with Claude Code covered the refusal of a monitor's prompt.
