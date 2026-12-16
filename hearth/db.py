"""Hearth's one database. The tables belong to the primitives that read them (conversation, wake); this
module only opens the file and says what is in it. The keeper, the plugin's hooks and monitor, and the
command all open it for themselves."""
import fcntl
import sqlite3
from contextlib import contextmanager

from hearth.home import Home

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    agent TEXT NOT NULL,
    pid INTEGER NOT NULL,
    pstart TEXT,
    named_main TEXT,
    monitor_pid INTEGER,
    monitor_pstart TEXT,
    started_at REAL NOT NULL,
    ended_at REAL
);
CREATE INDEX IF NOT EXISTS sessions_by_agent ON sessions (agent, ended_at);

CREATE TABLE IF NOT EXISTS mains (
    agent TEXT PRIMARY KEY,
    session_id TEXT,
    tries INTEGER NOT NULL DEFAULT 0,
    retry_at REAL,
    problem TEXT
);

CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY,
    agent TEXT NOT NULL,
    session_id TEXT NOT NULL,
    prompt_id TEXT NOT NULL,
    started_at REAL NOT NULL,
    heard_at REAL NOT NULL,
    ended_at REAL,
    outcome TEXT,
    UNIQUE (session_id, prompt_id)
);
CREATE INDEX IF NOT EXISTS turns_by_agent ON turns (agent, id);

CREATE TABLE IF NOT EXISTS wakes (
    id INTEGER PRIMARY KEY,
    agent TEXT NOT NULL,
    session_id TEXT,
    source TEXT NOT NULL,
    key TEXT NOT NULL,
    idem TEXT NOT NULL,
    note TEXT,
    raised_by TEXT,
    not_before REAL,
    held_until REAL,
    created_at REAL NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    turn_id INTEGER REFERENCES turns(id),
    shown_at REAL,
    finished_at REAL,
    cancel_reason TEXT,
    canceled_by TEXT,
    traceparent TEXT,
    UNIQUE (agent, source, idem)
);
CREATE INDEX IF NOT EXISTS wakes_by_state ON wakes (agent, state);
"""

# A store from before an agent had one conversation. Its wakes are owed whatever the store's shape, so
# they are carried over; its turns and conversations describe runs that no longer exist.
_CARRY_OVER = """
ALTER TABLE wakes RENAME TO old_wakes;
DROP INDEX IF EXISTS wakes_by_state;
DROP TABLE turns;
DROP TABLE check_state;
"""
_CARRY_WAKES = """
INSERT INTO wakes(id, agent, session_id, source, key, idem, note, not_before, created_at, state, attempts,
                  finished_at, cancel_reason, canceled_by, traceparent)
    SELECT w.id, w.agent, c.session_id, w.source, w.key, w.idem, w.note, w.not_before, w.created_at,
           CASE w.state WHEN 'running' THEN 'pending' ELSE w.state END, w.attempts,
           w.finished_at, w.cancel_reason, w.canceled_by, w.traceparent
    FROM old_wakes w JOIN conversations c ON c.id = w.conversation_id;
DROP TABLE old_wakes;
DROP TABLE conversations;
"""
# What has changed in the schema since, in order. Each is made once, in a new store as in an old one.
CHANGES = (
    "ALTER TABLE turns ADD COLUMN begun_by TEXT",
    "ALTER TABLE turns ADD COLUMN error TEXT",
    """CREATE TABLE problems (
        agent TEXT NOT NULL,
        kind TEXT NOT NULL,
        since REAL NOT NULL,
        text TEXT NOT NULL,
        over_at REAL,
        told_at REAL,
        tries INTEGER NOT NULL DEFAULT 0,
        retry_at REAL,
        failure TEXT,
        PRIMARY KEY (agent, kind)
    )""",
    "ALTER TABLE turns ADD COLUMN error_text TEXT",
)
VERSION = 1 + len(CHANGES)


def connect(home: Home) -> sqlite3.Connection:
    """Autocommit connection: every change is made inside ``transaction``, so it is on disk before
    anything is acknowledged."""
    home.ensure()
    conn = sqlite3.connect(home.db, isolation_level=None, timeout=30)
    conn.row_factory = sqlite3.Row
    if _version(conn) < VERSION:
        # SQLite doesn't wait for another process that is changing the journal mode: it fails.
        with open(home.root / "hearth.db.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if _version(conn) < VERSION:
                conn.execute("PRAGMA journal_mode=WAL")
                with transaction(conn):
                    _update(conn)
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _update(conn: sqlite3.Connection) -> None:
    old = conn.execute("SELECT 1 FROM sqlite_master WHERE name='conversations'").fetchone() is not None
    first = (_CARRY_OVER, SCHEMA, _CARRY_WAKES) if old else (SCHEMA,)
    for script in (first, *((change,) for change in CHANGES))[_version(conn):]:
        # Not executescript, which would commit the transaction this has to happen in.
        for statement in filter(str.strip, ";".join(script).split(";")):
            conn.execute(statement)
    conn.execute(f"PRAGMA user_version={VERSION}")


@contextmanager
def transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


@contextmanager
def opened(home: Home):
    conn = connect(home)
    try:
        yield conn
    finally:
        conn.close()
