# Wake

A durable request for an [agent's](AGENT.md) attention: where it came from, a key that identifies it, an optional note with who wrote it, and an optional time before which it must not be shown. It is for one [conversation](CONVERSATION.md): the one that set it, or the main one.

A wake carries a label and a note, never a payload. What the source wants the agent to look at is shown by the source's own tools.

The idea the rest follows from: a wake is a promise. It is written down before it is acknowledged, and it stays owed until a turn that was shown it has finished.

```mermaid
stateDiagram-v2
    [*] --> Pending: accepted
    Pending --> Running: shown to a turn
    Running --> Done: the turn finished
    Running --> Pending: the turn did not finish
    Pending --> Canceled: cancelled, with a reason
```

## Invariants

- **A wake is persisted before it is acknowledged.**
- **An accepted wake is never lost, and once a turn has finished with it, it is never shown again.**
- **A wake is done only when a turn that was shown it has finished.** Otherwise it is owed again, after a delay that doubles with each try, up to a cap.
- **A wake whose time passes while the agent is down is shown late, and says how late.** One is never shown early.
- A wake that may have been shown before says so.
- A wake is shown in the conversation it is for while that is running, and in the main one otherwise.
- A wake with a key its source has already used for that agent is acknowledged as a duplicate and raises nothing, however long ago the first was accepted. Only long-finished wakes are ever forgotten.
- The operator can list any wake and cancel a pending one, and an agent only its own. A listed wake says who set it. A cancel carries a reason and who cancelled it, both kept with the wake and shown wherever it is listed. A wake that a turn is being shown is not cancelled, and the refusal says so.
