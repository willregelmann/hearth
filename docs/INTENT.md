# Hearth

Keeps Claude Code agents running, each in one continuous conversation that a person can join at any moment.

Hearth keeps one question open for each agent: **is it there, in the same conversation as before, and has it been shown everything it was owed?**

An agent that exists only while a person types is half an agent. The alarm it set for tomorrow never fires, because the session that set it is closed. A crash or a reboot ends it, and nobody notices. Something falls due while it is down and is dropped without a word. Or it comes back as someone new, with an empty conversation in the place of the one it had.

Claude Code can run a session in the background, let a person join and leave it, and start a turn in it when something happens. Hearth adds what that leaves out: the session is brought back when it stops, as the same conversation, and what the agent was to be told is written down, so that being down makes it late and not lost. It also gives an agent time of its own, when nobody has asked it for anything. Agents are registered with a manifest and run with exactly the plugins they declare. Whatever else an agent needs, such as a memory or a way to talk to people, comes from those plugins, and Hearth doesn't know which they are.

Hearth is scaffolding. Each thing it adds is there because Claude Code doesn't yet do it, and none is Hearth's to keep. When Claude Code does one of them itself, Hearth lets go of its own: that is the project working, not failing.

When an agent stops working, its owner hears of it.

If an agent's main conversation is quietly replaced by an empty one, if it stays down and its owner isn't told, or if an accepted wake is lost, Hearth has failed at what it exists to do.
