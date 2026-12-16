"""What Hearth asks of Claude Code, and what it makes of the answers (docs/interfaces/CLAUDE-CODE.md)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Optional

import hearth
from hearth import page, telemetry
from hearth.agent import Agent, command
from hearth.home import Config, Home

PLUGIN_DIR = Path(hearth.__file__).parent / "plugin"
SCRUB = "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"
MANAGED_SETTINGS = (Path("/Library/Application Support/ClaudeCode/managed-settings.json"),
                    Path("/etc/claude-code/managed-settings.json"))
# Claude Code deletes a transcript nothing has written to for this many days, and the main conversation
# can't be brought back without its own.
KEEP_TRANSCRIPTS_DAYS = 36500
# Auto mode's own rules allow Claude Code's scheduling tools. This takes their place, and without this
# sentence it can be taken for an agent escaping its oversight.
WAKES = ("Waiting with wakes: running `{command} wake`, with its own options, to set, list or cancel the agent's own "
         "wakes. This is how the agent is meant to wait, in place of CronCreate and ScheduleWakeup. It covers that one "
         "command and nothing chained to it, piped into it or substituted in it")


_JOB = re.compile(r"backgrounded\W+([0-9a-f]{8})\b")


class ClaudeError(Exception):
    pass


def sent_by_a_person(transcript: str, prompt_id: str) -> Optional[bool]:
    """Whether a person sent any prompt of this turn, rather than Claude Code itself, another session or a
    plugin. None when the transcript doesn't say: a prompt gets there only after its own hook has run."""
    origins = []
    with suppress(OSError), open(transcript, errors="replace") as lines:
        for line in lines:
            if prompt_id in line:
                with suppress(ValueError):      # the last line can be half written
                    entry = json.loads(line)
                    if entry.get("type") == "user" and entry.get("promptId") == prompt_id:
                        origins.append(entry.get("origin") or {})
    return any(origin.get("kind") == "human" for origin in origins) if origins else None


def _env_in(path: Path) -> dict:
    try:
        env = json.loads(path.read_text()).get("env", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return env if isinstance(env, dict) else {}


class Claude:
    """The claude program, run as one agent. Every run goes through here, so each has that agent's
    environment and no other's."""

    def __init__(self, agent: Agent, home: Home, config: Config):
        self.agent, self.home = agent, home
        self.program = config.claude or shutil.which("claude") or "claude"
        self.env = agent.environment(home)

    def _run(self, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
        try:
            return subprocess.run([self.program, *args], cwd=self.agent.workdir, env=self.env, text=True,
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ClaudeError(f"claude {args[0]} did not finish in {timeout:g}s") from None
        except OSError as exc:
            if not self.agent.workdir.is_dir():
                raise ClaudeError(f"the working directory {self.agent.workdir} does not exist") from exc
            raise ClaudeError(f"could not run {self.program}: {exc.strerror or exc}") from exc

    def _list(self, *args: str) -> list:
        done = self._run(*args)
        what = " ".join(("claude", *args[:2]))
        if done.returncode != 0:
            raise ClaudeError(f"{what} exited {done.returncode}")
        try:
            found = json.loads(done.stdout)
        except ValueError:
            raise ClaudeError(f"{what} printed something that isn't JSON") from None
        if not isinstance(found, list) or not all(isinstance(entry, dict) for entry in found):
            raise ClaudeError(f"{what} printed something unexpected")
        return found

    def installed_plugins(self) -> list:
        return [p for p in self._list("plugin", "list", "--json") if isinstance(p.get("id"), str)]

    def signed_in(self) -> bool:
        return self._run("auth", "status").returncode == 0

    def sign_in_ended(self, now: float) -> bool:
        """Whether nobody is signed in, or the sign-in has run out."""
        done = self._run("auth", "status")
        try:
            expires = datetime.fromisoformat(json.loads(done.stdout)["loginExpiresAt"]).timestamp()
        except (ValueError, KeyError, TypeError):
            expires = None      # not every way of signing in runs out
        return done.returncode != 0 or (expires is not None and expires <= now)

    # Sessions ------------------------------------------------------------------------------------

    def has_transcript(self, session_id: str) -> bool:
        """Whether Claude Code has the conversation. It keeps each in the folder it began in, and after the
        working directory changes it can name another, so this goes by the id alone."""
        return any((self.agent.config_dir / "projects").glob(f"*/{session_id}.jsonl"))

    def session_id(self, job: str) -> str:
        found = next((r.get("sessionId") for r in self._list("agents", "--json", "--all") if r.get("id") == job), None)
        if not isinstance(found, str):
            raise ClaudeError(f"claude agents does not list the session {job} it started")
        return found

    def job_ids(self, session_id: str) -> list:
        """The ids ``claude attach``, ``stop`` and ``rm`` know a background session by."""
        return [r["id"] for r in self._list("agents", "--json", "--all")
                if r.get("sessionId") == session_id and isinstance(r.get("id"), str)]

    def start(self, options: list, session_id: Optional[str]) -> str:
        """Start a background session with no prompt, so that no turn runs: a new conversation, or the one
        with this id. Options are not remembered from its last run, so they are always given. Returns the
        job's id."""
        resume = ["--resume", session_id] if session_id else []
        done = self._run("--bg", *resume, "--name", self.agent.name, *options, timeout=120)
        self._check(done, "--bg")
        job = _JOB.search(done.stdout)
        if job is None:
            raise ClaudeError("claude --bg did not say which session it started")
        return job.group(1)

    def stop(self, job: str) -> None:
        self._run("stop", job)

    def start_again(self, job: str) -> None:
        """Start a session that has just been stopped, as the same session and from the same settings file.
        Not for one stopped earlier: if its transcript has gone since, Claude Code begins it anew."""
        self._check(self._run("respawn", job, timeout=120), "respawn")

    def _check(self, done: subprocess.CompletedProcess, what: str) -> None:
        if done.returncode != 0:
            said = (done.stderr.strip() or done.stdout.strip()).splitlines()
            raise ClaudeError(said[-1] if said else f"claude {what} exited {done.returncode}")

    def clear(self, session_id: str) -> None:
        """Take the session's job away, running or not. Its conversation stays. Claude Code starts a copy
        beside a job it still lists when that job's conversation is resumed."""
        for job in self.job_ids(session_id):
            self.discard(job)

    def discard(self, job: str) -> None:
        self.stop(job)
        self._run("rm", job)

    def attach(self, job: str) -> None:
        os.execvpe(self.program, [self.program, "attach", job], self.env)

    def interactive(self, options: list) -> None:
        os.execvpe(self.program, [self.program, *options], self.env)

    # Options -------------------------------------------------------------------------------------

    def options(self, *, main: bool, session_id: Optional[str] = None) -> list:
        """The options every session of the agent is started with. The manifest's own arguments come first:
        one of them may take any number of values."""
        agent = self.agent
        args = [*agent.claude_args, "--settings", str(self.write_settings(main=main, session_id=session_id)),
                "--permission-mode", agent.permission_mode]
        if agent.model:
            args += ["--model", agent.model]
        for directory in (*agent.existing_plugin_dirs(), PLUGIN_DIR):
            args += ["--plugin-dir", str(directory)]
        return args

    def write_settings(self, *, main: bool, session_id: Optional[str] = None) -> Path:
        settings = self.settings(main=main, session_id=session_id)
        self._check_scrub(settings["env"])
        path = self.agent.manifest.parent / ("main.settings.json" if main else "beside.settings.json")
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings-")
        with os.fdopen(fd, "w") as f:
            json.dump(settings, f, indent=2)
        os.replace(tmp, path)
        return path

    def settings(self, *, main: bool, session_id: Optional[str] = None) -> dict:
        """What every session of the agent is configured with, and where the main one is told its own id, once
        it has one. The environment is repeated here because a background session does not inherit the
        caller's."""
        declared = {p.id for p in self.agent.plugins if p.id}
        return {
            "enabledPlugins": {p["id"]: p["id"] in declared for p in self.installed_plugins()},
            "env": {**self.agent.identity(self.home), **telemetry.identity(self.env, self.agent.name),
                    "CLAUDE_CODE_DISABLE_CRON": "1",
                    # Under memory pressure Claude Code would end the plugin's monitor in an idle session.
                    "CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP": "1",
                    # The id rather than a flag: the programs a session runs inherit this, other sessions included.
                    **({"AGENT_MAIN_SESSION": session_id} if session_id else {})},
            "cleanupPeriodDays": KEEP_TRANSCRIPTS_DAYS,
            "worktree": {"bgIsolation": "none"},
            "autoMode": {"allow": ["$defaults", WAKES.format(command=command(sys.executable))],
                         "soft_deny": ["$defaults", *self.agent.needs_a_yes]},
            # Nobody may be watching the main session, and a question nobody answers holds its turn forever.
            "permissions": {"denyInsteadOfPrompting": main,
                            # What these start later looks typed, and would be taken for a person.
                            "deny": ["CronCreate", "ScheduleWakeup"],
                            "allow": [f"{tool}(/{page.path(self.agent).resolve()})" for tool in ("Read", "Edit")]},
        }

    def _check_scrub(self, env: dict) -> None:
        """With this on, Claude Code hides CLAUDE_CONFIG_DIR from hooks and plugins, and they would act as
        the owner rather than as this agent. Settings decide over the environment, in this order."""
        project = self.agent.workdir / ".claude"
        sources = [*((str(p), _env_in(p)) for p in MANAGED_SETTINGS), ("the agent's manifest", env),
                   *((str(p), _env_in(p)) for p in (project / "settings.local.json", project / "settings.json",
                                                    self.agent.config_dir / "settings.json")),
                   ("the environment", self.env)]
        where, value = next(((name, str(e[SCRUB])) for name, e in sources if SCRUB in e), (None, ""))
        if value.strip().lower() in ("1", "true", "yes", "on"):
            raise ClaudeError(f"{SCRUB} is on (in {where}). It hides CLAUDE_CONFIG_DIR from this agent's plugins, "
                              f"which would then act as you rather than as {self.agent.name}. Turn it off to run "
                              "the agent.")
