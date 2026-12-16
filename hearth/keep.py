"""Keep: each agent's main conversation running, and the same one brought back when it stops
(docs/capabilities/KEEP.md)."""
import fcntl
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional

from hearth import agent as agents
from hearth import conversation, tell, wake
from hearth.claude import Claude, ClaudeError
from hearth.db import opened, transaction
from hearth.home import Config, Home
from hearth.telemetry import Telemetry

log = logging.getLogger("hearth")

KEEP_EVERY_S = 5.0
FORGET_EVERY_S = 3600.0
# A turn is recorded some time after the moment it is said to have ended: its hook has to start, and to wait
# for the store.
RECORDED_WITHIN_S = 120.0


class NotKept(Exception):
    """The main conversation is not running, and why."""


@contextmanager
def _only_one(path: Path, *, wait: bool):
    with open(path, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        yield


def is_kept(home: Home) -> bool:
    """Whether a keeper is running for this home."""
    try:
        with _only_one(home.lock, wait=False):
            return False
    except BlockingIOError:
        return True
    except FileNotFoundError:
        return False


class Keeper:
    def __init__(self, home: Home, config: Config, clock: Callable[[], float] = time.time,
                 telemetry: Optional[Telemetry] = None):
        self.home, self.config, self.clock = home, config, clock
        self.telemetry = telemetry or Telemetry()
        self._read: dict = {}        # each agent as its manifest last read
        self._sign_ins: dict = {}    # whether each one's sign-in had ended, and when that was looked at

    def bring_up(self, agent: agents.Agent) -> str:
        """The id of the main conversation's session, started or brought back if it isn't running. Raises
        NotKept, and never starts an empty conversation in the place of one that has been going."""
        with self._alone_with(agent) as conn:
            return self._bring_up(conn, agent)

    def put_down(self, agent: agents.Agent) -> None:
        """Stop the main session. Its conversation stays."""
        with self._alone_with(agent) as conn:
            self._put_down(conn, agent)
            with transaction(conn):
                conversation.note_settled(conn, agent.name)

    def restart(self, agent: agents.Agent, *, anew: bool = False) -> str:
        """Stop the main session, and start the same conversation or a new one. Nobody else can start one in
        between."""
        with self._alone_with(agent) as conn:
            self._put_down(conn, agent)
            with transaction(conn):
                conversation.note_settled(conn, agent.name)
                if anew:
                    conversation.begin_anew(conn, agent.name)
            return self._bring_up(conn, agent)

    @contextmanager
    def _alone_with(self, agent: agents.Agent):
        """The store, while nobody else starts or stops the agent's main session."""
        with _only_one(agent.manifest.parent / "main.lock", wait=True), opened(self.home) as conn:
            yield conn

    def _bring_up(self, conn, agent: agents.Agent) -> str:
        main = conversation.main(conn, agent.name)
        session_id = main["session_id"] if main else None
        if conversation.has_process(conversation.session(conn, session_id)):
            return session_id
        with transaction(conn):
            conversation.settle_gone(conn, agent.name, self.clock(), self.config.delay)
            conversation.trying(conn, agent.name, self.clock(), self.config.delay)
        try:
            came_up = self._start(conn, agent, session_id)
            problem = None
        except (ClaudeError, NotKept, OSError) as exc:
            problem = str(exc)
        with transaction(conn):
            conversation.note_problem(conn, agent.name, problem)
        self.telemetry.started(agent.name, problem is None)
        if problem:
            raise NotKept(problem)
        return came_up

    def _start(self, conn, agent: agents.Agent, session_id) -> str:
        agent.prepare()
        claude = Claude(agent, self.home, self.config)
        resume = session_id if self._has_begun(conn, claude, session_id) else None
        if not claude.signed_in():
            raise NotKept(f"Claude Code is not signed in for {agent.name}. {how_to_open(agent)}, then use /login.")
        options = claude.options(main=True, session_id=resume)
        if session_id:
            claude.clear(session_id)
        since = self.clock()
        try:
            job = claude.start(options, resume)
        except ClaudeError as exc:
            raise NotKept(f"Claude Code would not start the session: {exc} (to open it as this agent: "
                          f"{how_to_open(agent)})") from exc
        came_up = self._wait_for(conn, claude, job, since)
        if not resume:
            self._name(conn, claude, job, came_up)
        return came_up

    def _name(self, conn, claude: Claude, job: str, session_id: str) -> None:
        """Make a new session the main one. Claude Code chooses its id, so it can be told that id only by
        starting it again. It becomes the main one once it has stopped: what is due would begin a turn in it."""
        claude.stop(job)
        self._wait_until_gone(conn, claude.agent, session_id)
        with transaction(conn):
            conversation.set_main(conn, claude.agent.name, session_id)
        claude.write_settings(main=True, session_id=session_id)
        since = self.clock()
        claude.start_again(job)
        self._wait_for(conn, claude, job, since)

    def _wait_for(self, conn, claude: Claude, job: str, since: float) -> str:
        """The id of the session, once it has itself reported in."""
        session_id, deadline = claude.session_id(job), time.monotonic() + self.config.start_timeout_s
        while time.monotonic() < deadline:
            row = conversation.session(conn, session_id)
            if row is not None and row["started_at"] >= since:
                if conversation.is_running(row):
                    return session_id
                if not conversation.has_process(row):
                    raise NotKept("the session started, and stopped again at once")
            time.sleep(0.1)
        claude.discard(job)
        raise NotKept(f"Claude Code took the session, but it did not start in {self.config.start_timeout_s:g}s")

    def _has_begun(self, conn, claude: Claude, session_id) -> bool:
        """Whether there is a conversation to go back to. A session that never had a turn left none."""
        if session_id is None:
            return False
        if claude.has_transcript(session_id):
            return True
        if conversation.has_had_a_turn(conn, session_id):
            raise NotKept(f"the main conversation {session_id} can't be brought back: its transcript is gone from "
                          f"{claude.agent.config_dir / 'projects'}. Put it back, or begin a new main conversation with: "
                          f"agent {claude.agent.name} --new")
        return False

    def _put_down(self, conn, agent: agents.Agent) -> None:
        main = conversation.main(conn, agent.name)
        if main is None or main["session_id"] is None:
            return
        Claude(agent, self.home, self.config).clear(main["session_id"])
        self._wait_until_gone(conn, agent, main["session_id"])

    def _wait_until_gone(self, conn, agent: agents.Agent, session_id: str) -> None:
        row, deadline = conversation.session(conn, session_id), time.monotonic() + self.config.start_timeout_s
        while conversation.has_process(row):
            if time.monotonic() > deadline:
                raise NotKept(f"{agent.name}'s main session (process {row['pid']}) was told to stop and has not")
            time.sleep(0.1)
        with transaction(conn):
            conversation.settle_gone(conn, agent.name, self.clock(), self.config.delay)

    def tend(self, name: str) -> None:
        """One look at one agent."""
        with opened(self.home) as conn:
            with transaction(conn):
                conversation.settle_gone(conn, name, self.clock(), self.config.delay)
            main = conversation.main(conn, name)
            row = conversation.session(conn, main["session_id"]) if main else None
            runs = conversation.has_process(row)
            if runs and not self._is_to_be_replaced(conn, row):
                if main["tries"] and not conversation.lacks(row) and self.clock() - row["started_at"] >= self.config.settled_s:
                    with transaction(conn):
                        conversation.note_settled(conn, name)
                return
            if main and (main["retry_at"] or 0) > self.clock():
                return
        try:
            agent = self._load(name)
            session_id = self._replace(agent) if runs else self.bring_up(agent)
            log.info("agent %s: its main conversation is running (%s)", name, session_id)
        except NotKept as exc:
            log.error("agent %s: its main conversation is not running: %s", name, exc)

    def _is_to_be_replaced(self, conn, row) -> bool:
        """Whether a running session needs a new start and can have it. That drops whoever has it open, and
        nothing says whether anyone has, so it waits until nothing has happened there for a while."""
        if not conversation.is_running(row) or not conversation.lacks(row):
            return False
        quiet = conversation.quiet_since(conn, row)
        return quiet is not None and self.clock() - quiet >= self.config.quiet_s

    def _replace(self, agent: agents.Agent) -> str:
        with self._alone_with(agent) as conn:
            main = conversation.main(conn, agent.name)
            row = conversation.session(conn, main["session_id"]) if main else None
            if self._is_to_be_replaced(conn, row):
                log.info("agent %s: starting its main session again: %s", agent.name, conversation.lacks(row))
                self._put_down(conn, agent)
            return self._bring_up(conn, agent)

    def look_after(self, name: str) -> None:
        """One look at one agent, and at whether its owner has something to hear about it."""
        self.tend(name)
        try:
            self._read[name] = agents.load(self.home, name)
        except agents.ManifestError:
            pass        # reported by tend; the owner is told the way the manifest said before
        if name in self._read:
            self._tell(self._read[name])

    def _tell(self, agent: agents.Agent) -> None:
        with opened(self.home) as conn:
            wrong = tell.found(conn, agent, self._sign_in_ended(agent), f"To sign in, {how_to_open(agent)}, then use /login.",
                               self.clock())
            with transaction(conn):
                tell.note(conn, agent.name, wrong, self.clock())
            for problem in tell.of(conn, agent.name):
                if tell.is_news(problem, self.clock()):
                    failure = tell.run(agent, self.home, problem)
                    if failure is not None:
                        log.error("agent %s: the command that tells its owner failed: %s", agent.name, failure)
                    with transaction(conn):
                        tell.told(conn, problem, failure, self.clock(), self.config.delay)

    def _sign_in_ended(self, agent: agents.Agent) -> bool:
        ended, looked_at = self._sign_ins.get(agent.name, (False, 0.0))
        if self.clock() - looked_at >= self.config.sign_in_s:
            try:
                ended = Claude(agent, self.home, self.config).sign_in_ended(self.clock())
            except ClaudeError as exc:
                log.error("agent %s: could not see whether it is signed in: %s", agent.name, exc)
            self._sign_ins[agent.name] = ended, self.clock()
        return ended

    def _load(self, name: str) -> agents.Agent:
        try:
            return agents.load(self.home, name)
        except agents.ManifestError as exc:
            with opened(self.home) as conn, transaction(conn):
                conversation.trying(conn, name, self.clock(), self.config.delay)
                conversation.note_problem(conn, name, str(exc))
            raise NotKept(str(exc)) from exc

    def run(self, stop: threading.Event) -> None:
        """Look at every agent again and again. Each is tended on its own, so one that is slow to start, or
        won't, holds up no other."""
        self.home.ensure()
        busy: dict = {}
        forget_at, began, exported = 0.0, self.clock(), set()
        self.telemetry.watch(self._state)
        with _only_one(self.home.lock, wait=False), ThreadPoolExecutor(thread_name_prefix="keep") as pool:
            log.info("keeping the agents in %s", self.home.root)
            while not stop.is_set():
                for name in agents.names(self.home):
                    if name not in busy or busy[name].done():
                        if name in busy and busy[name].exception():
                            log.error("agent %s could not be looked after", name, exc_info=busy[name].exception())
                        busy[name] = pool.submit(self.look_after, name)
                if self.clock() >= forget_at:
                    forget_at = self.clock() + FORGET_EVERY_S
                    with opened(self.home) as conn, transaction(conn):
                        wake.forget_old(conn, self.clock())
                exported = self._export_turns(began, exported)
                stop.wait(min(KEEP_EVERY_S, self.config.tick_s * 5))

    def _export_turns(self, since: float, exported: set) -> set:
        """Export each turn that has ended and wasn't yet. Returns those that could still be met again."""
        if not self.telemetry.enabled:
            return exported
        with opened(self.home) as conn:
            ended = conversation.ended_turns(conn, max(since, self.clock() - RECORDED_WITHIN_S))
            for turn in ended:
                if turn["id"] not in exported:
                    self.telemetry.turn(turn, wake.of_turn(conn, turn["id"]))
        return {turn["id"] for turn in ended}

    def _state(self) -> dict:
        now, names = self.clock(), agents.names(self.home)
        with opened(self.home) as conn:
            mains = {name: conversation.main(conn, name) for name in names}
            return {"running": {name: int(bool(main) and conversation.is_monitored(
                                    conversation.session(conn, main["session_id"]))) for name, main in mains.items()},
                    "waiting": {name: len(wake.due(conn, name, now)) for name in names}}


def how_to_open(agent: agents.Agent) -> str:
    """Trust in a folder and signing in are the person's to give, in a session they open themselves."""
    return f"run: cd {agent.workdir} && agent {agent.name} --here"
