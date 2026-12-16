"""Conversation: a Claude Code session of one agent, one of which is its main one
(docs/primitives/CONVERSATION.md), and the turns that run in it.

Every function that changes something is called inside a ``db.transaction``.
"""
import sqlite3
import time
from typing import Optional

from hearth import proc, wake

FINISHED, FAILED, INTERRUPTED = "finished", "failed", "interrupted"
# What a turn can begin with. Claude Code's own events are what it tells a session of by itself, such as
# background work that ended or a message from another session.
PERSON, WAKE, OWN_TIME, EVENT = "person", "wake", "own time", "event"


# Which sessions are running ------------------------------------------------------------------------

def has_process(row: Optional[sqlite3.Row]) -> bool:
    """Whether the process the session ran in is alive, be it in this session or on its way to another:
    clearing a conversation ends its session a moment before the next one starts."""
    return row is not None and proc.is_same_process(row["pid"], row["pstart"])


def is_running(row: Optional[sqlite3.Row]) -> bool:
    return has_process(row) and row["ended_at"] is None


def is_monitored(row: Optional[sqlite3.Row]) -> bool:
    """Whether the plugin's monitor is at work in the session, which is the only way in for what is due."""
    return is_running(row) and row["monitor_pid"] is not None and proc.is_same_process(row["monitor_pid"],
                                                                                      row["monitor_pstart"])


def monitored(conn: sqlite3.Connection, session_id: str, pid: int) -> None:
    """The monitor with this process id is at work in the session."""
    conn.execute("UPDATE sessions SET monitor_pid=?, monitor_pstart=? WHERE session_id=?",
                 (pid, proc.start_time(pid), session_id))


def session(conn: sqlite3.Connection, session_id: Optional[str]) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM sessions WHERE session_id=?", (session_id,)).fetchone()


def running(conn: sqlite3.Connection, agent: str) -> list:
    return [r for r in conn.execute("SELECT * FROM sessions WHERE agent=? AND ended_at IS NULL ORDER BY started_at",
                                    (agent,)) if is_running(r)]


def in_process(conn: sqlite3.Connection, pid: int) -> Optional[sqlite3.Row]:
    """The session a Claude Code process is in now. It can move to another without restarting."""
    return conn.execute("SELECT * FROM sessions WHERE pid=? AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1",
                        (pid,)).fetchone()


def started(conn: sqlite3.Connection, *, session_id: str, agent: str, pid: int, named_main: Optional[str],
            now: float, hold) -> None:
    """A session started, came back, or took over its process from another; one that only says so again,
    as after a compaction, is as it was. The one that takes over the main session's process is the main one
    from then on, which is how that follows a person who clears it. ``named_main`` is the session its
    process was told is the main one."""
    pstart = proc.start_time(pid)
    before = session(conn, session_id)
    if is_running(before) and (before["pid"], before["pstart"]) == (pid, pstart):
        return
    main_one = main(conn, agent)
    last = session(conn, main_one["session_id"]) if main_one else None
    if last is not None and (last["pid"], last["pstart"]) == (pid, pstart):
        set_main(conn, agent, session_id)
    _interrupt(conn, session_id, now, hold)
    for other in conn.execute("SELECT session_id FROM sessions WHERE pid=? AND ended_at IS NULL AND session_id<>?",
                              (pid, session_id)).fetchall():
        ended(conn, other["session_id"], pid, now, hold)
    conn.execute("INSERT OR REPLACE INTO sessions(session_id, agent, pid, pstart, named_main, started_at) "
                 "VALUES (?,?,?,?,?,?)", (session_id, agent, pid, pstart, named_main, now))


def ended(conn: sqlite3.Connection, session_id: str, pid: int, now: float, hold) -> None:
    if conn.execute("UPDATE sessions SET ended_at=? WHERE session_id=? AND pid=? AND ended_at IS NULL",
                    (now, session_id, pid)).rowcount:
        _interrupt(conn, session_id, now, hold)


def settle_gone(conn: sqlite3.Connection, agent: str, now: float, hold) -> None:
    """A session whose process has gone said nothing on its way out: end it, and the turn it was in."""
    for row in conn.execute("SELECT * FROM sessions WHERE agent=? AND ended_at IS NULL", (agent,)).fetchall():
        if not is_running(row):
            ended(conn, row["session_id"], row["pid"], now, hold)


# The main one --------------------------------------------------------------------------------------

def main(conn: sqlite3.Connection, agent: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM mains WHERE agent=?", (agent,)).fetchone()


def set_main(conn: sqlite3.Connection, agent: str, session_id: str) -> None:
    conn.execute("INSERT INTO mains(agent, session_id) VALUES (?,?) "
                 "ON CONFLICT(agent) DO UPDATE SET session_id=excluded.session_id", (agent, session_id))


def is_main(conn: sqlite3.Connection, agent: str, session_id: str) -> bool:
    row = main(conn, agent)
    return row is not None and row["session_id"] == session_id


def lacks(row: sqlite3.Row) -> Optional[str]:
    """What the main session, which is running, needs a new start for."""
    if not is_monitored(row):
        return "nothing that is due reaches it, because Hearth's monitor is not running in it"
    if row["named_main"] != row["session_id"]:
        return "other plugins can't tell that it is the main one, because it was cleared since it started"
    return None


def quiet_since(conn: sqlite3.Connection, row: sqlite3.Row) -> Optional[float]:
    """When something last happened in the session. None while a turn is under way in it."""
    last = conn.execute("SELECT * FROM turns WHERE session_id=? ORDER BY id DESC LIMIT 1", (row["session_id"],)).fetchone()
    if last is None:
        return row["started_at"]
    return None if last["ended_at"] is None else max(row["started_at"], last["ended_at"])


def begin_anew(conn: sqlite3.Connection, agent: str) -> None:
    """The next start is of a new main conversation: the owner asked for one."""
    conn.execute("DELETE FROM mains WHERE agent=?", (agent,))


def trying(conn: sqlite3.Connection, agent: str, now: float, delay) -> None:
    """A try at starting the main session is under way. It counts until the session has stayed up, so one
    that keeps dying young is waited for as long as one that won't start."""
    conn.execute("INSERT OR IGNORE INTO mains(agent) VALUES (?)", (agent,))
    tries = main(conn, agent)["tries"] + 1
    conn.execute("UPDATE mains SET tries=?, retry_at=? WHERE agent=?", (tries, now + delay(tries), agent))


def note_problem(conn: sqlite3.Connection, agent: str, problem: Optional[str]) -> None:
    conn.execute("UPDATE mains SET problem=? WHERE agent=?", (problem, agent))


def note_settled(conn: sqlite3.Connection, agent: str) -> None:
    conn.execute("UPDATE mains SET tries=0, retry_at=NULL WHERE agent=? AND tries>0", (agent,))


def has_had_a_turn(conn: sqlite3.Connection, session_id: str) -> bool:
    return conn.execute("SELECT 1 FROM turns WHERE session_id=?", (session_id,)).fetchone() is not None


# Turns --------------------------------------------------------------------------------------------

def turn(conn: sqlite3.Connection, session_id: str, prompt_id: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM turns WHERE session_id=? AND prompt_id=?", (session_id, prompt_id)).fetchone()


def close_others(conn: sqlite3.Connection, session_id: str, prompt_id: str, now: float, hold) -> None:
    """A turn is one prompt and everything that happens until the session is idle again, so a session has
    one at a time: when this prompt comes, any other still open is over and never said that it finished."""
    for row in _open_turns(conn, session_id):
        if row["prompt_id"] != prompt_id:
            end_turn(conn, row["id"], INTERRUPTED, now, hold)


def begin_turn(conn: sqlite3.Connection, agent: str, session_id: str, prompt_id: str, begun_by: str,
               now: float) -> int:
    """The turn is under way with this prompt: it begins, or a prompt has joined it. One that had stopped
    and is joined goes on."""
    conn.execute("INSERT INTO turns(agent, session_id, prompt_id, begun_by, started_at, heard_at) VALUES (?,?,?,?,?,?) "
                 "ON CONFLICT(session_id, prompt_id) DO UPDATE SET heard_at=excluded.heard_at, ended_at=NULL, outcome=NULL",
                 (agent, session_id, prompt_id, begun_by, now, now))
    return turn(conn, session_id, prompt_id)["id"]


def may_be_over(conn: sqlite3.Connection, session_id: str, heard_before: float) -> bool:
    """Whether a turn is open that nothing has been heard of since then. Its end may not have been recorded."""
    return any(row["heard_at"] <= heard_before for row in _open_turns(conn, session_id))


def rests_until(conn: sqlite3.Connection, agent: str, delay) -> float:
    """When the agent may next be given a turn. What makes one turn fail, such as a plan's limit, mostly
    makes the next one fail too, so it is left alone for longer with each failure in a row."""
    failed = failed_in_a_row(conn, agent)
    return max(row["ended_at"] for row in failed) + delay(len(failed)) if failed else 0.0


def failed_in_a_row(conn: sqlite3.Connection, agent: str) -> list:
    """The turns that have failed since one last finished, oldest first."""
    return conn.execute("SELECT * FROM turns WHERE agent=? AND outcome=? AND id > COALESCE((SELECT max(id) FROM turns "
                        "WHERE agent=? AND outcome=?), 0) ORDER BY id", (agent, FAILED, agent, FINISHED)).fetchall()


def began_with(conn: sqlite3.Connection, turn_id: int, begun_by: str) -> None:
    conn.execute("UPDATE turns SET begun_by=? WHERE id=?", (begun_by, turn_id))


def end_turn(conn: sqlite3.Connection, turn_id: int, outcome: str, now: float, hold, error: Optional[str] = None,
             error_text: Optional[str] = None) -> None:
    """Can come more than once for a turn: a hook may keep one going after it first stopped. ``error`` is
    Claude Code's name for what a failed one failed of, and ``error_text`` what it says about that."""
    conn.execute("UPDATE turns SET ended_at=?, outcome=?, error=?, error_text=? WHERE id=?",
                 (now, outcome, error, error_text, turn_id))
    if outcome == FINISHED:
        wake.finish(conn, turn_id, now)
    else:
        wake.release(conn, turn_id, now, hold)


def _open_turns(conn: sqlite3.Connection, session_id: str) -> list:
    return conn.execute("SELECT * FROM turns WHERE session_id=? AND ended_at IS NULL", (session_id,)).fetchall()


def _interrupt(conn: sqlite3.Connection, session_id: str, now: float, hold) -> None:
    for row in _open_turns(conn, session_id):
        end_turn(conn, row["id"], INTERRUPTED, now, hold)


def latest_turn_begun_by(conn: sqlite3.Connection, agent: str, begun_by: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM turns WHERE agent=? AND begun_by=? ORDER BY id DESC LIMIT 1",
                        (agent, begun_by)).fetchone()


def last_ended(conn: sqlite3.Connection, agent: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM turns WHERE agent=? AND ended_at IS NOT NULL ORDER BY ended_at DESC LIMIT 1",
                        (agent,)).fetchone()


def last_heard(conn: sqlite3.Connection, agent: str) -> Optional[float]:
    """When the agent last finished a turn or, if its main session has come up since, when it did."""
    return conn.execute("SELECT max(t) FROM (SELECT max(ended_at) AS t FROM turns WHERE agent=? AND outcome=? UNION ALL "
                        "SELECT started_at FROM sessions JOIN mains USING (session_id) WHERE mains.agent=?)",
                        (agent, FINISHED, agent)).fetchone()[0]


def unasked_today(conn: sqlite3.Connection, agent: str, now: float) -> int:
    """The turns that began today, by the machine's own day, without a person typing. One that failed is not
    counted: the service refused it, and the agent got nothing from it."""
    midnight = time.mktime((*time.localtime(now)[:3], 0, 0, 0, 0, 0, -1))
    return conn.execute("SELECT count(*) FROM turns WHERE agent=? AND started_at>=? AND begun_by<>? AND outcome IS NOT ?",
                        (agent, midnight, PERSON, FAILED)).fetchone()[0]


def recent_turns(conn: sqlite3.Connection, agent: str, limit: int) -> list:
    return conn.execute("SELECT t.*, (SELECT group_concat(DISTINCT w.source) FROM wakes w WHERE w.turn_id=t.id) "
                        "AS woken_by FROM turns t WHERE t.agent=? ORDER BY t.id DESC LIMIT ?", (agent, limit)).fetchall()


def ended_turns(conn: sqlite3.Connection, since: float) -> list:
    return conn.execute("SELECT * FROM turns WHERE ended_at > ? ORDER BY ended_at", (since,)).fetchall()
