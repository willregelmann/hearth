"""Fixtures. The only thing faked is the claude program (fake_claude.py); the keeper, the store, the
plugin's hooks and monitor, and the commands are the real ones."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from hearth import agent as agents
from hearth import keep
from hearth.home import Home

FAKE = Path(__file__).parent / "fake_claude.py"
SECRET_REPLY = "SECRET-REPLY-TEXT"


class FakeClaude:
    running = None      # the one the test now under way uses

    def __init__(self, root: Path):
        FakeClaude.running = self
        self.dir = root / "fake"
        self.dir.mkdir()
        self.path = root / "claude"
        self.path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
        self.path.chmod(0o755)

    def set(self, name: str, text: str = "") -> None:
        (self.dir / name).write_text(text)

    def unset(self, name: str) -> None:
        (self.dir / name).unlink(missing_ok=True)

    def type(self, session: str, text: str) -> None:
        self._give("typed", session, text)

    def send(self, session: str, text: str) -> None:
        """A prompt that no person typed."""
        self._give("sent", session, text)

    def _give(self, how: str, session: str, text: str) -> None:
        (self.dir / how).mkdir(exist_ok=True)
        (self.dir / f".{session}").write_text(text)
        (self.dir / f".{session}").replace(self.dir / how / session)

    def transcript(self, session: str) -> Path:
        return next(self.dir.parent.glob(f"*/projects/*/{session}.jsonl"))

    def refuse_configure(self, *ids: str) -> None:
        (self.dir / "unconfigurable").write_text("\n".join(ids))

    def refuse_install(self, *ids: str) -> None:
        (self.dir / "unknown-plugins").write_text("\n".join(ids))

    def entries(self, event: str) -> list:
        try:
            *lines, _unfinished = (self.dir / "log.jsonl").read_text().split("\n")
        except FileNotFoundError:
            return []
        return [e for e in map(json.loads, lines) if e["event"] == event]

    @property
    def starts(self) -> list:
        """Every start, but for the first of a new main session, which is only to learn its id."""
        return [s for s in self.entries("start") if not s["to_learn_its_id"]]

    def settled(self) -> None:
        """Wait until every background session has run all its start hooks. Hearth counts one as running from
        the first of them."""
        wait_until(lambda: len(self.entries("starting")) == len([s for s in self.entries("start") if s["job"] and s["source"] in
                                                                 ("startup", "resume")]), "every session to have started")

    def prompts(self, session: str = None) -> list:
        return [p for p in self.entries("prompt") if session in (None, p["session"])]

    def shown(self, session: str = None) -> str:
        """Everything the prompts' hooks put in front of the agent."""
        return "\n".join(c for p in self.prompts(session) for c in p["contexts"])


@pytest.fixture
def root():
    d = Path(tempfile.mkdtemp(prefix="hr-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def fake(root, monkeypatch):
    f = FakeClaude(root)
    monkeypatch.setenv("FAKE_CLAUDE_DIR", str(f.dir))
    for name in [n for n in os.environ if n.startswith(("HEARTH_", "CLAUDE"))]:
        monkeypatch.delenv(name)
    yield f
    for start in f.entries("start"):
        try:
            os.killpg(os.getpgid(start["pid"]), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    assert f.entries("hook-error") == []


@pytest.fixture
def home(root, fake) -> Home:
    """A home whose delays are short enough to wait out."""
    h = Home(root / "home")
    h.ensure()
    configure(h, fake)
    return h


def configure(home: Home, fake: FakeClaude, **values) -> None:
    settings = {"claude": str(fake.path), "tick_s": 0.05, "retry_s": 0.3, "retry_max_s": 2.0, "start_timeout_s": 10.0,
                "settled_s": 0.5, **values}
    (home.root / "config.toml").write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in settings.items()))


@pytest.fixture
def keeper(home):
    """Starts hearth keep. Stopping one and starting another is a restart."""
    running = []

    def start():
        stop = threading.Event()
        thread = threading.Thread(target=keep.Keeper(home, home.config()).run, args=(stop,))
        thread.start()

        def end():
            stop.set()
            thread.join()
        running.append(end)
        return end

    yield start
    for end in running:
        end()


def wait_until(condition, what: str = "the condition", timeout: float = 15.0):
    """Poll until ``condition()`` is truthy, and return its value."""
    deadline = time.monotonic() + timeout
    while True:
        value = condition()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.02)


def quiet(seconds: float = 0.8) -> None:
    """Give Hearth time to do something it should not, so that its not doing it means something."""
    time.sleep(seconds)


def register(home: Home, root: Path, name: str = "ash", *lines: str) -> agents.Agent:
    """Register an agent whose directories sit under ``root``. ``lines`` is more of its manifest."""
    work = root / f"{name}-work"
    work.mkdir(exist_ok=True)
    text = "\n".join([f'workdir = "{work}"', f'config_dir = "{root / (name + "-claude")}"', *lines, ""])
    return agents.add(home, name, text)


def main_session(home: Home, name: str = "ash") -> str:
    """The agent's main session, once it is running and can be reached."""
    def running():
        main = status(home, name)["main"]
        return main["session"] if main["running"] and not main["lacks"] else None
    session = wait_until(running, f"{name}'s main session to be running")
    FakeClaude.running.settled()
    return session


def status(home: Home, name: str = "ash") -> dict:
    report = json.loads(hearth(home, "status", "--json").stdout)
    return next(a for a in report["agents"] if a["name"] == name)


def wakes(home: Home) -> dict:
    """Every wake's state, by its note."""
    return {w["note"]: w["state"] for w in json.loads(hearth(home, "wake", "list", "--all", "--json").stdout)}


def hearth(home: Home, *args: str, stdin: str = "", env: dict = None, check: bool = True,
           command: str = "main") -> subprocess.CompletedProcess:
    done = subprocess.run([sys.executable, "-c", f"import sys; from hearth.cli import {command} as c; sys.exit(c())", *args],
                          input=stdin, capture_output=True, text=True, timeout=60,
                          env={**os.environ, "HEARTH_HOME": str(home.root), **(env or {})})
    assert not check or done.returncode == 0, done.stderr
    return done


def agent(home: Home, *args: str, **kwargs) -> subprocess.CompletedProcess:
    done = hearth(home, *args, command="join", **kwargs)
    FakeClaude.running.settled()
    return done
