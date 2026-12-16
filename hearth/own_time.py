"""Own time: a turn an agent is given with nothing asked of it (docs/capabilities/GIVE-TIME.md)."""
import os
import signal
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from hearth import conversation, page
from hearth.agent import Agent
from hearth.said import said
from hearth.times import duration, stamp

# Claude Code gives up on a prompt's hook after 30 seconds, and then the turn is shown nothing at all.
COMMAND_S = 15.0
LAST_LIMIT = 1000

ABOUT = ("Nobody asked for anything. This is time of your own, as long as you want it to be. Choose one thing and spend "
         "it on that: try out one of the unfinished ideas on your page, even roughly; look into something you are curious "
         "about; or go and look at something you haven't seen before. An idea doesn't need anyone's request, and finding "
         "out that it doesn't work is a result. Put the results in a file in your working directory, and a line or "
         "two on your page: what came of it, where it is, and what you would try next. Tell your owner or "
         "another agent if it would interest them. You can also leave it, when there is something you would rather wait for.")


def is_due(conn: sqlite3.Connection, agent: Agent, session_id: str, now: float) -> bool:
    """Whether the agent is to be given time now, in this session. The interval is counted from the last
    time it was given any, so restarts don't put it off, and however many went by it is given one."""
    plan = agent.own_time
    if plan is None or not conversation.is_main(conn, agent.name, session_id) or not plan.is_open(now):
        return False
    quiet, last_given = conversation.quiet_since(conn, conversation.session(conn, session_id)), last(conn, agent.name)
    return (quiet is not None and now - quiet >= plan.quiet_s
            and (last_given is None or now - last_given["started_at"] >= plan.every_s))


def last(conn: sqlite3.Connection, agent: str) -> Optional[sqlite3.Row]:
    return conversation.latest_turn_begun_by(conn, agent, conversation.OWN_TIME)


def _what_it_did(agent: Agent) -> Path:
    return agent.manifest.parent / "own-time.txt"


def remember(agent: Agent, reply: str) -> None:
    """Keep what the agent said at the end of its own time, for the next one. It is the agent's, so it is
    kept beside its page."""
    _what_it_did(agent).write_text(reply if len(reply) <= LAST_LIMIT else reply[:LAST_LIMIT] + " [cut short here]")


def gather(agent: Agent, before: Optional[sqlite3.Row], now: float, room: int) -> str:
    """What the turn is shown, so that the agent doesn't have to remember to look for it."""
    parts = [ABOUT, page.show(agent), _last_time(agent, before, now)]
    room -= len("\n\n".join(parts))
    outputs = _outputs(agent)
    for waiting, (command, printed) in zip(range(len(outputs), 0, -1), outputs):
        part = _newest(command, printed, room // waiting - 2)
        parts.append(part)
        room -= len(part) + 2
    return "\n\n".join(parts)


def _newest(command: str, printed: str, room: int) -> str:
    """What a command printed, or its last whole lines that fit: the newest come last."""
    whole = f"`{command}` printed:\n{printed}"
    if len(whole) <= room:
        return whole
    lines = printed.split("\n")
    room -= len(_shortened(command, len(lines), len(lines)))
    kept = 0
    while room >= len(lines[-1 - kept]) + 1:
        room -= len(lines[-1 - kept]) + 1
        kept += 1
    return "\n".join((_shortened(command, len(lines) - kept, len(lines)), *lines[len(lines) - kept:]))


def _shortened(command: str, left_out: int, lines: int) -> str:
    return f"`{command}` printed {lines} lines, and the first {left_out} are left out here for room. Run it to see them all:"


def _last_time(agent: Agent, before: Optional[sqlite3.Row], now: float) -> str:
    if before is None:
        return "This is the first time you have had time of your own."
    when = f"You last had time of your own at {stamp(before['started_at'])}, {duration(now - before['started_at'])} ago"
    reply = _what_it_did(agent).read_text() if _what_it_did(agent).exists() else ""
    if not reply:
        return f"{when}."
    return f"{when}. What you said at the end of it:\n" + said(reply, by=None, id=f"hearth-own-time-{before['id']}")


def _outputs(agent: Agent) -> list:
    """What the manifest's commands print, unchanged: it can carry marks of its own."""
    commands = agent.own_time.show
    with ThreadPoolExecutor(max_workers=max(1, len(commands))) as pool:
        return list(zip(commands, pool.map(lambda command: _output(agent, command), commands)))


def _output(agent: Agent, command: str) -> str:
    with subprocess.Popen(["/bin/sh", "-c", command], cwd=agent.workdir, text=True, errors="replace",
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          start_new_session=True) as running:
        try:
            printed, _ = running.communicate(timeout=COMMAND_S)
        except subprocess.TimeoutExpired:
            os.killpg(running.pid, signal.SIGKILL)
            return f"(nothing: it did not finish in {COMMAND_S:g}s)"
    return (printed.rstrip("\n") or "(nothing)") + (f"\n(it exited {running.returncode})" if running.returncode else "")
