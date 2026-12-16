"""Wake: a durable request for an agent's attention (docs/primitives/WAKE.md).

Every function that changes wakes is called inside a ``db.transaction``, so a wake is on disk before
anyone is told it was accepted, and a wake and whatever else changes with it change together.
"""
import re
import sqlite3
from typing import Optional

from hearth.said import escape

PENDING, RUNNING, DONE, CANCELED = "pending", "running", "done", "canceled"
STATES = (PENDING, RUNNING, DONE, CANCELED)

SOURCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
MAX_KEY = 256
# As it is shown, with its marks escaped: a wake has to fit whole in what one hook may say to a session.
MAX_NOTE = 4000
TRACEPARENT_RE = re.compile(r"^[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")
# Long enough that a source raising a wake again can't be mistaken for a new one; the only rows ever dropped.
FORGET_AFTER_S = 180 * 24 * 3600.0


class WakeError(Exception):
    pass


def check_fields(source, key, note) -> None:
    """Refuse what is malformed or too long. Nothing is cut short to fit."""
    if not isinstance(source, str) or not SOURCE_RE.match(source):
        raise WakeError("a wake's source is a label of letters, digits, . : - and _, at most 64 characters")
    if not isinstance(key, str) or not key or len(key) > MAX_KEY or any(ord(c) < 32 for c in key):
        raise WakeError(f"a wake's key is a non-empty string of at most {MAX_KEY} characters, with no control characters")
    if note is not None and (not isinstance(note, str) or len(escape(note)) > MAX_NOTE):
        raise WakeError(f"a wake's note is a string of at most {MAX_NOTE} characters, counting each of & < > \" "
                        "as it is written when escaped")


def accept(conn: sqlite3.Connection, *, agent: str, session_id: Optional[str], source: str, key: str, idem: str,
           note: Optional[str], raised_by: Optional[str], not_before: Optional[float], now: float,
           traceparent: Optional[str] = None) -> tuple:
    """Persist a wake. Returns (id, duplicate): a wake from the same source for the same agent with
    the same ``idem`` is the one already accepted, however long ago."""
    row = conn.execute("SELECT id FROM wakes WHERE agent=? AND source=? AND idem=?", (agent, source, idem)).fetchone()
    if row is not None:
        return row["id"], True
    cur = conn.execute(
        "INSERT INTO wakes(agent, session_id, source, key, idem, note, raised_by, not_before, created_at, state, "
        "traceparent) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (agent, session_id, source, key, idem, note, raised_by, not_before, now, PENDING, traceparent))
    return cur.lastrowid, False


def due(conn: sqlite3.Connection, agent: str, now: float) -> list:
    """The agent's wakes whose time has come, whichever session each is for."""
    return conn.execute("SELECT * FROM wakes WHERE agent=? AND state=? AND COALESCE(not_before, 0) <= ? "
                        "AND COALESCE(held_until, 0) <= ? ORDER BY id", (agent, PENDING, now, now)).fetchall()


def take(conn: sqlite3.Connection, wakes: list, turn_id: int, now: float) -> None:
    """These wakes are being shown to this turn."""
    for w in wakes:
        conn.execute("UPDATE wakes SET state=?, attempts=attempts+1, turn_id=?, shown_at=? WHERE id=?",
                     (RUNNING, turn_id, now, w["id"]))


def finish(conn: sqlite3.Connection, turn_id: int, now: float) -> None:
    """The turn finished: what it was shown is done."""
    conn.execute("UPDATE wakes SET state=?, finished_at=? WHERE turn_id=? AND state=?", (DONE, now, turn_id, RUNNING))


def release(conn: sqlite3.Connection, turn_id: int, now: float, hold) -> None:
    """The turn failed or was interrupted: what it was shown is owed again, after ``hold(attempts)``."""
    for row in conn.execute("SELECT id, attempts FROM wakes WHERE turn_id=? AND state=?", (turn_id, RUNNING)).fetchall():
        conn.execute("UPDATE wakes SET state=?, held_until=? WHERE id=?",
                     (PENDING, now + hold(row["attempts"]), row["id"]))


def of_turn(conn: sqlite3.Connection, turn_id: int) -> list:
    """The wakes this turn was the last to be shown."""
    return conn.execute("SELECT * FROM wakes WHERE turn_id=? ORDER BY id", (turn_id,)).fetchall()


MAX_REASON = 2000


def cancel(conn: sqlite3.Connection, wake_id, now: float, *, reason, by, agent: Optional[str] = None) -> None:
    """Cancel a pending wake. ``by`` is who cancels it: an agent's name, or "operator". With ``agent``,
    the wake must be that agent's."""
    if not isinstance(reason, str) or not reason.strip() or len(reason) > MAX_REASON:
        raise WakeError(f"a cancel needs a reason: a non-empty string of at most {MAX_REASON} characters")
    if not isinstance(by, str) or not by:
        raise WakeError("a cancel needs to say who cancels it")
    row = (conn.execute("SELECT state, agent FROM wakes WHERE id=?", (wake_id,)).fetchone()
           if isinstance(wake_id, int) else None)
    if row is None:
        raise WakeError(f"no wake {wake_id}")
    if agent is not None and row["agent"] != agent:
        raise WakeError(f"wake {wake_id} is not {agent}'s: an agent cancels only its own wakes")
    if row["state"] == RUNNING:
        raise WakeError(f"wake {wake_id} is running: a turn has it, and it can't be cancelled")
    if row["state"] != PENDING:
        raise WakeError(f"wake {wake_id} is already {row['state']}")
    conn.execute("UPDATE wakes SET state=?, finished_at=?, cancel_reason=?, canceled_by=? WHERE id=?",
                 (CANCELED, now, reason, by, wake_id))


def forget_old(conn: sqlite3.Connection, now: float) -> int:
    return conn.execute("DELETE FROM wakes WHERE state IN (?,?) AND finished_at < ?",
                        (DONE, CANCELED, now - FORGET_AFTER_S)).rowcount


def listing(conn: sqlite3.Connection, *, agent: Optional[str] = None, states=(PENDING, RUNNING),
            limit: int = 500) -> list:
    """Wakes, oldest first."""
    marks = ",".join("?" * len(states))
    return conn.execute(f"SELECT * FROM wakes WHERE state IN ({marks}) AND agent=COALESCE(?, agent) ORDER BY id LIMIT ?",
                        (*states, agent, limit)).fetchall()
