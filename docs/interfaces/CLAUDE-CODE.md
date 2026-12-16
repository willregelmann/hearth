# Claude Code

What Hearth asks of Claude Code, the one program it wraps and the only product the map names. This file holds what Hearth requires of it and what it assumes in return.

## What passes

| Direction | What crosses |
|---|---|
| Out | A background session for each main [conversation](../primitives/CONVERSATION.md), new or resumed by its id, with no prompt |
| Out | With every session: the [agent's](../primitives/AGENT.md) configuration directory, environment, model, permission mode and plugins, and Hearth's own [plugin](PLUGIN.md) |
| Out | To the main conversation alone, `AGENT_MAIN_SESSION=1` in its environment |
| Out | Requests to list the background sessions, join one, or stop one |
| Out | A question: is this agent signed in? |
| In | The plugin's hooks and monitor, run in every session, interactive or in the background |

## Invariants

- **A prompt that Claude Code makes by itself can be told from one a person typed.** Claude Code's own scheduling, whose prompts can't, is switched off.
- **Hearth never changes Claude Code's own state: not its sign-in, not which folders it trusts, not its transcripts.** It configures sessions only by what it starts them with.
- **What Claude Code says it started counts as started only once the session itself has reported in.**
- **Any plugin can tell the main conversation by `AGENT_MAIN_SESSION=1`, whether or not it knows of Hearth. No other session of the agent has it, even one opened from inside the main one.**
- A session is given its options every time it is started. None is assumed to be remembered.
- A transcript is kept for as long as the agent may need it, however long it is idle.
- The location of the Claude Code program is configuration, so that something else can stand in for it.
