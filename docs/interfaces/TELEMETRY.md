# Telemetry

What the keeper exports through OpenTelemetry: traces, metrics and logs, to whatever collector the standard `OTEL_*` variables name. On the other side is the operator's observability stack. It sees what only Hearth can: whether each [agent](../primitives/AGENT.md) is there, what it is owed, and how late it is shown it. Claude Code exports its own telemetry about what happens inside a turn, and the two join on the session and the prompt.

## What passes

| Signal | What it shows |
|---|---|
| A turn's span | One turn: its agent, [conversation](../primitives/CONVERSATION.md) and prompt, how it ended, and what began it, linked to the trace each [wake](../primitives/WAKE.md) was raised in when the raiser named one |
| Agent measurements | Whether each main conversation is running and can be reached, and tries at starting one, by outcome |
| Turn measurements | Turns by outcome and by what began them, and how long they took |
| Wake measurements | Wakes that are due and not yet done, and how late each was shown |
| Logs | The keeper's own log |

## Invariants

- **Telemetry is configured only by the standard `OTEL_*` variables. With none set, Hearth exports nothing and behaves exactly the same.**
- **Nothing Hearth does waits on telemetry or fails because of it.** A collector that is slow, down or refusing costs signals, and stopping the keeper waits on it only for a bounded time.
- **Telemetry never carries a prompt, a reply or a wake's note.**
- Every measurement and span carries the agent it is about.
- Claude Code's own telemetry, when it is on, carries the same agent.
- Telemetry that was asked for but can't be produced, such as when the exporter isn't installed, is reported in the log, never silently absent.
- Turns that end while no keeper is running are not exported.
