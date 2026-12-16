# Conversation

A Claude Code session of one [agent](AGENT.md). One of them is the agent's main conversation: it goes on for as long as the agent does, through crashes and restarts, and a person can join it and leave it without stopping it. Others can run beside it, such as a session a person opens as the agent in some other folder.

A turn is one prompt and everything that happens until the session is idle again. It is not a thing of its own: it happens in a conversation and leaves a record.

## Invariants

- **An agent has one main conversation, and it is never replaced without the owner asking.** When it can't be brought back, that is reported, and no empty one takes its place.
- **The main conversation is the one its session is in.** When a person clears it or moves it to another, that one is the main conversation from then on.
- A session beside the main one never becomes it.
- A conversation counts as running only while its process lives. A process that has exited but not been reaped is not alive, and a process id that now belongs to another process is not this one. This holds on every supported operating system and in every time zone.
- A conversation has one turn at a time. What arrives during a turn joins it or waits for it. A turn that had stopped and is joined is under way again.
- A turn finished only if Claude Code said so. One that failed, was interrupted, or ended because its session died did not. Nor did one whose end was never recorded, once its session shows that it is over.
- Every turn leaves exactly one record: agent, conversation, what began it, when it started and ended, how it ended, and which [wakes](WAKE.md) it was shown. A record never holds prompt or reply text.
- A turn counts as begun by a person only if Claude Code says that a person sent it. It says so only once the turn is under way, so until the turn ends, one that shows no sign of another origin is taken for a person's.
