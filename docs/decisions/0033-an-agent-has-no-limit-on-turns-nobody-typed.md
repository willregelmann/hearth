# An agent has no limit on turns nobody typed

Supersedes the daily limit in [ADR-0031](0031-an-agent-has-a-daily-limit-on-turns-nobody-typed-and-a-list-of-what-needs-a-yes.md): that every turn no person typed counts, that one that failed doesn't, and that a wake past the limit stays due.

## Context and Problem Statement

An agent got at most 100 turns a day that nobody typed, unless its manifest said otherwise, so that agents answering each other would stop and spending would end. An agent that works with others can reach that in ordinary use. Then its wakes wait for the next day, and what Claude Code tells it, such as that background work ended, is lost. Does it need the limit?

## Considered Options

* Keep the limit, with a higher default or off by default
* No limit, and deal with what it was covering for

## Decision Outcome

Chosen option: the second. The owner holds that a limit like this stands in for a weakness in the design or the prompts (2026-12-20).

* **Agents end an exchange by themselves.** Tried with Sonnet on 2026-12-20, with nothing limiting them: 15 conversations between two agents shown messages as Front Desk's Hermes plugin shows them, and 6 between Claude Code agents using its plugin, all ended within 7 messages.
* **What an agent does unasked shows on [status](../interfaces/STATUS.md)**, as the number of turns nobody typed today.
* **What ends spending is the plan's own limit.**

### Consequences

* Good, because nothing an agent is owed waits for the next day or is lost.
* Bad, because agents that did go on answering each other would do so until the plan's limit, which is shared with everything else on the account.

### Confirmation

[Agent](../primitives/AGENT.md) and [Deliver](../capabilities/DELIVER.md) no longer name a limit. A test covers the number on status.
