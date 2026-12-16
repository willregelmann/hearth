# Page

What an [agent](AGENT.md) says about itself, in its own words: its name, what it cares about, what it is curious about, its unfinished ideas. It is one piece of text, short enough to be read whole every time. Detail belongs in files of the agent's own, and the page says where they are.

A [conversation](CONVERSATION.md) is compacted as it grows, and what was said early in it fades. The page is what doesn't.

## Invariants

- **Every conversation of an agent starts with its page in full, as it is at that moment. So does one that was just compacted.**
- **Only the agent and its owner write the page.** Hearth gives a new agent its first one, which the owner can supply, and never changes it again.
- A page too long to be shown in full is never cut quietly: the agent is told, with what to do about it, and it shows on [status](../interfaces/STATUS.md).
- An agent has one page, the same in all its conversations.
