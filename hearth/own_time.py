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

ABOUT = ("Nobody asked for anything. This is time of your own: follow something you are curious about, carry on with "
         "an unfinished idea, look around, or write on your page. Doing nothing is a fine answer: then just end the "
         "turn.")


def is_due(conn: sqlite3.Connection, agent: Agent, session_id: str, now: float) -> bool:
    """Whether the agent is to be given time now, in this session. It is measured from when the session
    came up, so time that passed while it was down is not made up."""
    plan, main = agent.own_time, conversation.main(conn, agent.name)
    if plan is None or main is None or main["session_id"] != session_id or not plan.is_open(now):
        return False
    came_up = conversation.session(conn, session_id)["started_at"]
    latest, last_given = conversation.latest_turn(conn, session_id), last(conn, agent.name)
    if latest is not None and latest["ended_at"] is None:
        return False
    return (now - max(came_up, last_given["started_at"] if last_given else 0) >= plan.every_s
            and now - max(came_up, latest["ended_at"] if latest else 0) >= plan.quiet_s)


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
    try:
        reply = _what_it_did(agent).read_text()
    except FileNotFoundError:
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
