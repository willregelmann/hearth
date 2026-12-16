"""Tell: the owner hears when an agent stops working, and when that is over (docs/capabilities/TELL.md).

Every function that changes something is called inside a ``db.transaction``.
"""
import os
import signal
import sqlite3
import subprocess
from typing import Optional

from hearth import conversation
from hearth.agent import Agent
from hearth.home import Home
from hearth.times import duration, stamp

DOWN, SIGNED_OUT, FAILING, LIMIT, SILENT = "down", "signed-out", "failing", "limit", "silent"
# One start or turn that fails is often put right by the next.
TRIES = 3
COMMAND_S = 30.0
# The errors a turn ends with, by Claude Code's names, when the agent has to be signed in again.
SIGN_IN_ERRORS = ("authentication_failed", "oauth_org_not_allowed")


def found(conn: sqlite3.Connection, agent: Agent, sign_in_ended: bool, how_to_sign_in: str, now: float) -> dict:
    """What is wrong with the agent now: what to say about each problem, by its name."""
    wrong, name = {}, agent.name
    main, last = conversation.main(conn, name), conversation.last_ended(conn, name)
    failed = conversation.failed_in_a_row(conn, name)
    if main is not None and main["tries"] >= TRIES:
        why = main["problem"] or "each time it started, its session soon stopped, or what is due could not reach it"
        wrong[DOWN] = f"{name}'s main conversation can't be kept running. {main['tries']} tries in a row have failed: {why}"
    if sign_in_ended or (last is not None and last["error"] in SIGN_IN_ERRORS):
        wrong[SIGNED_OUT] = f"{name} is not signed in to Claude Code, so it can do nothing. {how_to_sign_in}"
    elif len(failed) >= TRIES:
        wrong[FAILING] = (f"{name}'s last {len(failed)} turns have failed. Claude Code says ({failed[-1]['error']}): "
                          f"{failed[-1]['error_text']} What is due is tried again, less and less often, until a turn finishes.")
    if conversation.unasked_today(conn, name, now) >= agent.unasked_turns_a_day:
        wrong[LIMIT] = (f"{name} has had its {agent.unasked_turns_a_day} turns for today that nobody typed. Its wakes wait "
                        "for tomorrow. What you type still works.")
    heard = conversation.last_heard(conn, name)
    if agent.silent_after_s is not None and heard is not None and now - heard >= agent.silent_after_s:
        wrong[SILENT] = f"{name} has finished no turn since {stamp(heard)}, {duration(now - heard)} ago."
    return wrong


def note(conn: sqlite3.Connection, agent: str, wrong: dict, now: float) -> None:
    """Keep a record of each problem until its end has been told."""
    for kind, text in wrong.items():
        conn.execute("INSERT INTO problems(agent, kind, since, text) VALUES (?,?,?,?) ON CONFLICT(agent, kind) "
                     "DO UPDATE SET text=excluded.text, over_at=NULL", (agent, kind, now, text))
    for row in of(conn, agent):
        if row["kind"] not in wrong and row["over_at"] is None:
            conn.execute("UPDATE problems SET over_at=?, tries=0, retry_at=NULL WHERE agent=? AND kind=?",
                         (now, agent, row["kind"]))


def of(conn: sqlite3.Connection, agent: str) -> list:
    return conn.execute("SELECT * FROM problems WHERE agent=? ORDER BY since, kind", (agent,)).fetchall()


def is_news(problem: sqlite3.Row, now: float) -> bool:
    """Whether its beginning, or its end, is still to be told."""
    return (problem["told_at"] is None or problem["over_at"] is not None) and (problem["retry_at"] or 0) <= now


def run(agent: Agent, home: Home, problem: sqlite3.Row) -> Optional[str]:
    """Run the manifest's command with the news on its standard input. Returns what went wrong, if
    anything did. An agent whose manifest names no command has nobody to tell."""
    if agent.tell is None:
        return None
    over = problem["over_at"] is not None
    text = problem["text"] if not over else (f"Over since {stamp(problem['over_at'])}: {problem['text']} "
                                             f"(It began at {stamp(problem['since'])}.)")
    env = {**agent.environment(home), "HEARTH_PROBLEM": problem["kind"], "HEARTH_PROBLEM_STATE": "over" if over else "began"}
    try:
        with subprocess.Popen(["/bin/sh", "-c", agent.tell], cwd=agent.manifest.parent, env=env, text=True, errors="replace",
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              start_new_session=True) as running:
            try:
                _, said = running.communicate(text + "\n", timeout=COMMAND_S)
            except subprocess.TimeoutExpired:
                os.killpg(running.pid, signal.SIGKILL)
                return f"it did not finish in {COMMAND_S:g}s"
    except OSError as exc:
        return str(exc)
    return f"it exited {running.returncode}: {said.strip()[-300:]}" if running.returncode else None


def told(conn: sqlite3.Connection, problem: sqlite3.Row, failure: Optional[str], now: float, delay) -> None:
    """The command was run with this news. One that failed is tried again later."""
    where = (problem["agent"], problem["kind"])
    if failure is not None:
        tries = problem["tries"] + 1
        conn.execute("UPDATE problems SET tries=?, retry_at=?, failure=? WHERE agent=? AND kind=?",
                     (tries, now + delay(tries), failure, *where))
    elif problem["over_at"] is None:
        conn.execute("UPDATE problems SET told_at=?, tries=0, retry_at=NULL, failure=NULL WHERE agent=? AND kind=?",
                     (now, *where))
    else:
        conn.execute("DELETE FROM problems WHERE agent=? AND kind=? AND over_at IS NOT NULL", where)
