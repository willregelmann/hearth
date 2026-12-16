# Claude Code

What Hearth asks of Claude Code, the one program it wraps and the only product the map names. This file holds what Hearth requires of it and what it assumes in return.

## What passes

| Direction | What crosses |
|---|---|
| Out | A background session for each main [conversation](../primitives/CONVERSATION.md), new or resumed by its id, with no prompt |
| Out | With every session: the [agent's](../primitives/AGENT.md) configuration directory, environment, model, permission mode and plugins, and Hearth's own [plugin](PLUGIN.md) |
| Out | To the main conversation, its own session id in its environment, as `AGENT_MAIN_SESSION` |
| Out | Requests to list the background sessions, join one, stop one, or start one again that it has just stopped |
| Out | A question: is this agent signed in? |
| In | Whether there is a transcript with a given session id in the agent's configuration directory, and whether it says that a person sent a given prompt |
| In | The plugin's hooks and monitor, run in every session, interactive or in the background |

## Invariants

- **A prompt that Claude Code makes by itself can be told from one a person typed.** Claude Code's own scheduling, whose prompts can't, is switched off.
- **Hearth never changes Claude Code's own state: not its sign-in, not which folders it trusts, not its transcripts.** It configures sessions only by what it starts them with.
- **What Claude Code says it started counts as started only once the session itself has reported in.**
- **A session is the main one when `AGENT_MAIN_SESSION` is its own session id, so any plugin can tell, whether or not it knows of Hearth.** A session opened from inside the main one can inherit the variable, and then it names another session.
- A person who clears the main conversation gives it a new id, and its running session still has the old one in its environment. It is [started again](../capabilities/KEEP.md) with the new one.
- The session's background work is not ended for want of memory, because the plugin's monitor is part of it.
- A session is given its options every time it is started. None is assumed to be remembered.
- A transcript is kept for as long as the agent may need it, however long it is idle.
- The location of the Claude Code program is configuration, so that something else can stand in for it.
