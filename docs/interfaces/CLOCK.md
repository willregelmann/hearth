# Clock

Time, which is what makes a [wake](../primitives/WAKE.md) due and another try come round. On the other side is the machine's own clock.

## What passes

| Firing | What it does |
|---|---|
| Not-before time reached | Makes a wake due |
| Delay after a turn that didn't finish has passed | Makes the wakes it was shown due again |
| Delay after the agent's last failed turn has passed | Lets it be given a turn again |
| A turn has been under way for long | Has its session signalled, which shows whether it still is |
| Nothing has happened for a while in a session that needs a new start | Lets it have one |
| Delay after a session was started has passed | Lets its main conversation be started again if it isn't running |

## Invariants

- **A wake is never shown before its not-before time.**
- A firing that couldn't happen on time happens late rather than not at all.
