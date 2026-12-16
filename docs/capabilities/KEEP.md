# Keep

Keeping each [agent's](../primitives/AGENT.md) main [conversation](../primitives/CONVERSATION.md) running. Hearth looks at every agent again and again, starts the main conversation of one that has none, and brings back the same conversation when its session has stopped, whether it crashed, was stopped, or went down with the machine.

An agent is there when what is due can reach it. A session that goes on running with no way in for what is due is replaced by a new session of the same conversation.

The conversation doesn't depend on being kept. It goes on while Hearth is stopped or restarted, and nothing brings it back until Hearth runs again.

## Invariants

- **What comes back is the same conversation, with everything in it, or nothing.**
- **A main conversation that isn't running or can't be reached, and why, shows on [status](../interfaces/STATUS.md).**
- **Starting, stopping or restarting Hearth never disturbs a running conversation.**
- **A running session is replaced only when it can't be reached or no longer knows that it is the main one, and only once nothing has happened in it for a while.** Never during a turn.
- Bringing one back starts no turn by itself.
- Bringing one back is tried again after a delay that doubles with each try in a row, up to a cap. A session that keeps dying soon after it starts, or that can't be reached, is waited for in the same way as one that won't start.
- One agent that won't start holds up no other.
- At most one keeper runs for a Hearth home. A second one refuses to start.
- A main conversation is never started twice, whoever asks for it and however many ask at once. Nobody else can start one between the stop and the start of a restart.
- Where the agent works can change without losing its conversation.
- What only a person can give, trust in a folder and signing in, is asked of them with what to do. Hearth never gives it in their place.
