# Agent

A registered Claude Code agent: a name and a manifest. The manifest is the whole of the agent as Hearth knows it: the folder its main [conversation](CONVERSATION.md) works in, the Claude Code configuration directory it uses, an optional model, the permission mode it runs with, extra environment, what it may do and how many turns it gets unasked, how its owner is [told](../capabilities/TELL.md) when it stops working, when it is given [time of its own](../capabilities/GIVE-TIME.md), and the plugins it loads with the options each needs. What the agent says about itself is its [page](PAGE.md). Everything else it is lives in Claude Code, in that configuration directory.

All of a home's agents run as one OS user. What keeps them apart is configuration, not custody: each has its own configuration directory unless its manifest points somewhere else, and nothing stops one from reading another's files or credentials.

## Invariants

- **An agent's plugins are exactly the ones its manifest declares, plus Hearth's own.** It loads nothing else, including plugins that happen to be installed in its configuration directory.
- **Every process run for an agent is that agent's and no other's, whatever the process that started it was set to.** The configuration directory a manifest names is the one Claude Code uses, so an agent in Claude Code's default directory runs as a person's plain `claude` there does.
- An agent whose plugins could not tell which agent they belong to is not started, and the reason is given.
- A declared plugin that could not be installed or loaded is reported on [status](../interfaces/STATUS.md), never silently missing.
- **Adding, removing or reloading one agent never disturbs another.**
- A manifest that can't be read is reported, and leaves a running conversation as it is.
- Removing an agent stops its main conversation and keeps everything else: its directory, its page, its conversations and its wakes. Registering it again brings the same conversation back.
- **An agent never waits for a person to allow something.** It runs in the permission mode its manifest names, or in one where Claude Code judges each action itself, and in its main conversation whatever would have been asked is refused instead.
- **An agent has a daily limit on turns that no person typed, in all its conversations together.** One that failed is not counted, because the agent got nothing from it. Past the limit, only a person begins a turn, and a person's own prompt is never refused.
- **An agent is told, at the start of every conversation, what it may do without asking and what needs its owner's yes.** The owner can change both lists. Claude Code's judge is given what needs a yes, and Hearth never loosens the judge's own rules to fit what the agent may do.
- A [wake](WAKE.md) and a conversation belong to exactly one agent.
