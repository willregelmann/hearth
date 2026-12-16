# The owner is told of a problem by a command the manifest names

## Context and Problem Statement

An agent that stops working says nothing, because the one that would say it has stopped. Status shows it only to someone who looks. The owner wants to hear when the main session can't be brought back, its sign-in has expired, the daily limit is reached or it has been silent too long, once for each problem and again when it is over (2026-12-15). Who notices, and how does the news travel?

## Considered Options

* Hearth sends the news itself, for example by mail or a web request
* A command the manifest names, run by the keeper
* Leave it to the operator's monitoring, through telemetry

## Decision Outcome

Chosen option: the second, which is the owner's. Hearth names no way of reaching anyone, and a plugin's own command can be the one that is run. The rest was decided by Claude.

* A problem is a row in the store from when it is found until its end has been told, so a restarted keeper doesn't tell it twice.
* A main conversation counts as not coming back after a few tries in a row, because one failed try is often put right by the next.
* A sign-in counts as ended when Claude Code says nobody is signed in or names an expiry that has passed, or when the last turn failed for it. The last kind is over when a turn finishes.
* Turns count as failing after a few in a row, whoever began them, and that is over when one finishes. The news holds the text Claude Code shows for the error, because at a plan's limit that says what is the matter and when it ends. It is kept in the turn's record for this, and is never the agent's reply.
* Silence is counted from the last turn that finished, or from when the main session last came up if that is later, so a machine that was off isn't reported as an agent that was silent. It is off unless the manifest sets it, because an agent with nothing to do is silent too.

### Consequences

* Good, because the store and status hold the same news the owner is sent.
* Bad, because nothing is told while the keeper itself isn't running. That is for whatever runs it to notice.

### Confirmation

[Tell](../capabilities/TELL.md) holds the rules, each with a test that fails when it is broken.
