"""Deliver: put the wakes that are due in front of the session each is for (docs/capabilities/DELIVER.md).

The plugin's monitor, one per session, only signals that something is due: a line it prints starts a turn,
or joins the one under way. The prompt hook then takes the wakes and shows them, so that what a turn was
shown and what is recorded as shown are the same.
"""
import os
import sqlite3
import time
from typing import Callable, Mapping, Optional

from hearth import agent as agents
from hearth import conversation, own_time, proc, wake
from hearth.db import opened, transaction
from hearth.home import Config, Home
from hearth.said import said
from hearth.times import duration, stamp

SIGNAL = "Something is due in this conversation. Hearth says what in this turn's context."
# Claude Code replaces hook output over 10,000 characters with a preview of it.
ROOM = 9500
FIRST_REPEAT_S, LAST_REPEAT_S = 60.0, 3600.0
GONE_EVERY_S = 10.0
LATE_AFTER_S = 1.0

ABOUT = ("A wake is a label and a note, not the content: the source's own tools show what it is about. Your reply is "
         "seen only by someone who has this conversation open. To reach anyone, use a tool that reaches them.")
MAY_BE_SEEN = "This may have been shown to an earlier turn that did not finish, so some of it may be done."


def is_signal(prompt: str) -> bool:
    return prompt.startswith("<task-notification>") and SIGNAL in prompt


def came_from(prompt: str) -> str:
    """Who seems to have begun a turn with this prompt. Claude Code wraps most of its own events in one of these
    tags. What has neither counts as a person's until the turn ends, because only then does Claude Code say who
    sent it, and turning a person away would lose what they wrote."""
    return conversation.EVENT if prompt.startswith(("<task-notification>", "<cross-session-message ")) else conversation.PERSON


def due_here(conn: sqlite3.Connection, config: Config, agent: str, session_id: str, now: float) -> list:
    """The due wakes that are this session's to show: its own, and in the main conversation also those of
    sessions that are not running. None are while the agent rests after a failure."""
    due = wake.due(conn, agent, now) if now >= conversation.rests_until(conn, agent, config.delay) else []
    if not conversation.is_main(conn, agent, session_id):
        return [w for w in due if w["session_id"] == session_id]
    elsewhere = {r["session_id"] for r in conversation.running(conn, agent)} - {session_id}
    return [w for w in due if w["session_id"] not in elsewhere]


def has_own_time(conn: sqlite3.Connection, home: Home, config: Config, agent: str, session_id: str, now: float) -> bool:
    """Whether the agent is to be given time of its own here. A manifest that can't be read gives none; the
    keeper reports it."""
    try:
        return (now >= conversation.rests_until(conn, agent, config.delay)
                and own_time.is_due(conn, agents.load(home, agent), session_id, now))
    except agents.ManifestError:
        return False


def is_spent(conn: sqlite3.Connection, home: Home, agent: str, now: float) -> bool:
    """Whether the agent has had all the turns nobody typed that it gets today. While its manifest can't be
    read it gets as many as one that names no limit."""
    try:
        limit = agents.load(home, agent).unasked_turns_a_day
    except agents.ManifestError:
        limit = agents.DEFAULT_UNASKED_TURNS_A_DAY
    return conversation.unasked_today(conn, agent, now) >= limit


def due_now(conn: sqlite3.Connection, home: Home, config: Config, agent: str, session_id: str, now: float) -> frozenset:
    """Everything the session is to be signalled for. A signal also settles whether a turn is still under
    way: it joins one that is, and comes as a prompt of its own when the turn is over. One that could only
    be refused is not sent."""
    due = {"turn"} if conversation.may_be_over(conn, session_id, now - config.check_turn_s) else set()
    if not is_spent(conn, home, agent, now):
        due.update(w["id"] for w in due_here(conn, config, agent, session_id, now))
        if not due and has_own_time(conn, home, config, agent, session_id, now):
            due.add("own time")
    return frozenset(due)


def show(w: sqlite3.Row, session_id: str, now: float) -> str:
    """One wake: its label and what Hearth knows of it, then its note."""
    about = [f"Wake {w['id']} from {w['source']}" + (f", set by {w['raised_by']}" if w["raised_by"] not in (None, w["source"]) else "") + "."]
    if w["session_id"] not in (None, session_id):
        about.append("It was for another of your conversations, which is not running.")
    if w["attempts"]:
        about.append(MAY_BE_SEEN)
    if w["not_before"] is not None and now - w["not_before"] >= LATE_AFTER_S:
        about.append(f"It was due at {stamp(w['not_before'])}, {duration(now - w['not_before'])} ago.")
    return " ".join(about) + note(w)


def note(w: sqlite3.Row) -> str:
    """A wake's note, on a line of its own, as the words of whoever set it."""
    if not w["note"]:
        return ""
    by = None if w["raised_by"] == w["agent"] else w["raised_by"] or w["source"]
    return "\n" + said(w["note"], by=by, id=f"hearth-wake-{w['id']}-{w['created_at']:.0f}")


def compose(wakes: list, session_id: str, now: float) -> tuple:
    """What a turn is told of these wakes, and the ones it had room for. The rest stay due."""
    parts, shown, room = [], [], ROOM - len(ABOUT)
    for w in wakes:
        part = show(w, session_id, now)
        if shown and len(part) + 2 > room:
            break
        parts.append(part)
        shown.append(w)
        room -= len(part) + 2
    parts.append(ABOUT)
    return "\n\n".join(parts), shown


def watch(home: Home, config: Config, env: Mapping[str, str], emit: Callable[[str], None],
          clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> None:
    """The monitor: signal while something is due here, until the Claude Code process it belongs to has
    gone. A signal can wait behind a long turn, so it is repeated less and less often."""
    agent, pid = env.get("HEARTH_AGENT"), env.get("CLAUDE_PID", "")
    if not agent or not pid.isdigit():
        return
    pid = int(pid)
    signaled, repeat_at, repeat, look_at = frozenset(), 0.0, FIRST_REPEAT_S, 0.0
    with opened(home) as conn:
        while True:
            now = clock()
            if now >= look_at:
                if not proc.exists(pid):
                    return
                look_at = now + GONE_EVERY_S
            here = conversation.in_process(conn, pid)
            if here and here["monitor_pid"] != os.getpid():
                with transaction(conn):
                    conversation.monitored(conn, here["session_id"], os.getpid())
            due = due_now(conn, home, config, agent, here["session_id"], now) if here else frozenset()
            if due and (due != signaled or now >= repeat_at):
                repeat = FIRST_REPEAT_S if due != signaled else min(repeat * 2, LAST_REPEAT_S)
                repeat_at = now + repeat
                emit(SIGNAL)
            signaled = due
            sleep(config.tick_s)


def claude_pid(env: Mapping[str, str]) -> int:
    """The Claude Code process a hook runs under."""
    given: Optional[str] = env.get("CLAUDE_PID")
    return int(given) if given and given.isdigit() else os.getppid()
