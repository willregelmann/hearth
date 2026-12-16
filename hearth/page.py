"""Page: what an agent writes about itself (docs/primitives/PAGE.md). It is a file in the agent's directory.
Hearth writes it once, when the agent is registered, and from then on only reads it."""
from pathlib import Path

from hearth.agent import Agent

# Claude Code replaces hook output over 10,000 characters with a preview of it, and the page is also shown
# beside other things.
LIMIT = 4000

SEED = """# {name}

## What I care about

## What I'm curious about

## Unfinished ideas
"""


def path(agent: Agent) -> Path:
    return agent.manifest.parent / "page.md"


def begin(agent: Agent, seed: str) -> None:
    """Give a new agent its page. One that has a page keeps it."""
    with open(path(agent), "x") as f:
        f.write(seed)


def read(agent: Agent) -> str:
    """What the page says. One that was never written, or was deleted, says nothing."""
    try:
        return path(agent).read_text(errors="replace")
    except FileNotFoundError:
        return ""


def show(agent: Agent) -> str:
    """The page in full, with where it is. One that is too long says so."""
    text = read(agent)
    intro = (f"Your page, {path(agent)}, as it is now. It is what you keep about yourself: your name, what you care "
             "about, what you are curious about, your unfinished ideas. Only you and your owner write it, every "
             "conversation of yours starts with it, and it changes when one of you edits the file.")
    if len(text) > LIMIT:
        intro += (f" It is {len(text)} characters long and only its first {LIMIT} are shown here, so you don't see "
                  "the rest. Open the file and move detail from it into files in your working directory, leaving a line "
                  "that says where each is, until the page fits.")
    return f"{intro}\n\n{text[:LIMIT] or '(It is empty.)'}"
