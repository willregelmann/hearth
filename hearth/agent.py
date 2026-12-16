"""Agent: a registered Claude Code agent, which is its name and its manifest (docs/primitives/AGENT.md).

The manifest is a TOML file at ``<home>/agents/<name>/agent.toml``. Registering an agent puts it there,
removing one takes it away, and everything reads it from there, so the files are the registry.
"""
import json
import os
import re
import shlex
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional

from hearth import times
from hearth.home import Home

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MANIFEST = "agent.toml"

_TOP_KEYS = {"workdir", "config_dir", "model", "permission_mode", "env", "claude_args", "plugin", "marketplace",
             "own_time", "unasked_turns_a_day", "may", "needs_a_yes", "tell", "silent_after"}
# What Claude Code accepts for --permission-mode.
PERMISSION_MODES = ("acceptEdits", "auto", "bypassPermissions", "manual", "dontAsk", "plan")
DEFAULT_PERMISSION_MODE = "auto"
DEFAULT_UNASKED_TURNS_A_DAY = 100

MAY = (
    "Doing anything in the agent's own working directory and in the agent's own repositories",
    "Reading the web",
    "Sending messages to other agents and to the agent's owner",
)
# Read by the model that judges the agent's actions in auto mode, as well as by the agent.
NEEDS_A_YES = (
    "Spending money",
    "Contacting anyone but the agent's owner and other agents",
    "Changing the owner's systems: anything outside the agent's own working directory and repositories",
    "Changing the agent's own access: its manifest, its settings and permissions, its credentials, or what it is allowed to do",
)


# What Claude Code sets for the programs a session runs, which a session of its own must not inherit.
_OF_ONE_SESSION = frozenset("""
    CLAUDECODE CLAUDE_CODE_BRIDGE_SESSION_ID CLAUDE_CODE_CHILD_NOTES_DIR CLAUDE_CODE_CHILD_SESSION
    CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_EXECPATH CLAUDE_CODE_HOST_SHORT_TEMP_DIRS CLAUDE_CODE_MESSAGING_SOCKET
    CLAUDE_CODE_MESSAGING_TOKEN CLAUDE_CODE_SESSION_ATTENDED CLAUDE_CODE_SESSION_ID
    CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS CLAUDE_EFFORT CLAUDE_JOB_DIR CLAUDE_PID CLAUDE_PLUGIN_DATA
    CLAUDE_PLUGIN_ROOT CLAUDE_PROJECT_DIR AGENT_MAIN_SESSION TRACEPARENT
""".split())


class ManifestError(Exception):
    pass


def claude_default_dir() -> Path:
    return Path.home() / ".claude"


def command(python: str) -> str:
    """The hearth command as an agent is told to write it, and as it is allowed to."""
    return f"{shlex.quote(python)} -P -m hearth"


@dataclass(frozen=True)
class Plugin:
    """A directory loaded with ``--plugin-dir``, or an id (``name@marketplace``) installed into the
    agent's configuration directory."""
    dir: Optional[Path] = None
    id: Optional[str] = None
    options: tuple = ()          # (name, value) pairs the manifest gives the plugin's userConfig

    @property
    def label(self) -> str:
        return self.id if self.id else str(self.dir)

    def config_id(self) -> Optional[str]:
        """The id Claude Code keeps this plugin's options under: its own id, or for a directory loaded
        with --plugin-dir, the name in its plugin.json with "@inline". None when that can't be read."""
        if self.id:
            return self.id
        try:
            name = json.loads((self.dir / ".claude-plugin" / "plugin.json").read_text()).get("name")
        except (OSError, ValueError, AttributeError):
            return None
        return f"{name}@inline" if isinstance(name, str) and name else None


DAY_S = 24 * 3600


@dataclass(frozen=True)
class OwnTime:
    """How often, once its main conversation has been quiet a while, and between which hours of the
    machine's day the agent is given time of its own, and the commands whose output it is shown."""
    every_s: float
    quiet_s: float = 900.0
    opens_s: float = 0.0
    closes_s: float = 0.0
    show: tuple = ()

    def is_open(self, now: float) -> bool:
        """The hours can run past midnight. Opening and closing at the same time is the whole day."""
        local = time.localtime(now)
        passed = (local.tm_hour * 3600 + local.tm_min * 60 + local.tm_sec - self.opens_s) % DAY_S
        return passed < ((self.closes_s - self.opens_s) % DAY_S or DAY_S)


@dataclass(frozen=True)
class Agent:
    name: str
    manifest: Path
    workdir: Path
    config_dir: Path
    model: Optional[str] = None
    env: Mapping[str, str] = field(default_factory=dict)
    claude_args: tuple = ()
    permission_mode: str = DEFAULT_PERMISSION_MODE
    plugins: tuple = ()
    marketplaces: tuple = ()
    own_time: Optional[OwnTime] = None
    unasked_turns_a_day: int = DEFAULT_UNASKED_TURNS_A_DAY
    may: tuple = MAY
    needs_a_yes: tuple = NEEDS_A_YES
    tell: Optional[str] = None
    silent_after_s: Optional[float] = None

    def identity(self, home: Home) -> dict:
        """The variables that make a process this agent's. ``config_dir`` is the directory Claude Code is to
        use, and it uses its own default only while CLAUDE_CONFIG_DIR is unset: naming the default there
        makes it look for its sign-in and its own state somewhere else."""
        mine = dict(self.env)
        if self.config_dir.resolve() != claude_default_dir().resolve():
            mine["CLAUDE_CONFIG_DIR"] = str(self.config_dir)
        mine.update(HEARTH_HOME=str(home.root), HEARTH_AGENT=self.name, HEARTH_PYTHON=sys.executable)
        return mine

    def environment(self, home: Home, base: Optional[Mapping[str, str]] = None) -> dict:
        """What a program run for this agent sees. It is never taken for part of whatever session, or of
        whichever agent, Hearth was run from."""
        base = os.environ if base is None else base
        env = {k: v for k, v in base.items() if k not in _OF_ONE_SESSION and k != "CLAUDE_CONFIG_DIR"}
        env.update(self.identity(home))
        return env

    def prepare(self) -> None:
        for directory in (self.workdir, self.config_dir):
            if _is_default(directory, self.manifest.parent):
                directory.mkdir(parents=True, exist_ok=True)

    def existing_plugin_dirs(self) -> list:
        return [p.dir for p in self.plugins if p.dir is not None and p.dir.is_dir()]


def _is_default(path: Path, agent_dir: Path) -> bool:
    return path.parent == agent_dir


def agent_dir(home: Home, name: str) -> Path:
    return home.agents / name


def check_name(name: str) -> None:
    if not NAME_RE.match(name):
        raise ManifestError(f"{name!r} is not a usable agent name: use lowercase letters, digits, - and _, "
                            "starting with a letter or digit, at most 64 characters")


def names(home: Home) -> list:
    try:
        entries = sorted(home.agents.iterdir())
    except OSError:
        return []
    return [e.name for e in entries if NAME_RE.match(e.name) and (e / MANIFEST).is_file()]


def exists(home: Home, name: str) -> bool:
    return NAME_RE.match(name) is not None and (agent_dir(home, name) / MANIFEST).is_file()


def load(home: Home, name: str) -> Agent:
    check_name(name)
    path = agent_dir(home, name) / MANIFEST
    try:
        text = path.read_text()
    except OSError as exc:
        raise ManifestError(f"{path}: {exc.strerror or exc}") from exc
    return parse(name, path, text)


def _path(value, base: Path, what: str) -> Path:
    if not isinstance(value, str) or not value:
        raise ManifestError(f"{what} must be a path")
    p = Path(value).expanduser()
    return p if p.is_absolute() else (base / p)


def parse(name: str, path: Path, text: str) -> Agent:
    """Read a manifest. Anything it can't make sense of is an error, so a typo is never a silent default."""
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ManifestError(f"{path}: {exc}") from exc
    unknown = sorted(set(doc) - _TOP_KEYS)
    if unknown:
        raise ManifestError(f"{path}: unknown setting {', '.join(unknown)}")
    here = path.parent
    workdir = _path(doc["workdir"], here, "workdir") if "workdir" in doc else here / "work"
    config_dir = _path(doc["config_dir"], here, "config_dir") if "config_dir" in doc else here / "claude"
    model = doc.get("model")
    if model is not None and (not isinstance(model, str) or not model):
        raise ManifestError("model must be a string")
    env = doc.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise ManifestError("env must be a table of strings")
    if "CLAUDE_CONFIG_DIR" in env:
        raise ManifestError("name the configuration directory with config_dir, not in env")
    if "AGENT_MAIN_SESSION" in env:
        raise ManifestError("AGENT_MAIN_SESSION tells one session from the others, and env is for all of them")
    claude_args = doc.get("claude_args", [])
    if not isinstance(claude_args, list) or not all(isinstance(a, str) for a in claude_args):
        raise ManifestError("claude_args must be a list of strings")
    if any(a in ("--permission-mode", "--dangerously-skip-permissions") or a.startswith("--permission-mode=")
           for a in claude_args):
        raise ManifestError("name the permission mode with permission_mode, not in claude_args")
    permission_mode = doc.get("permission_mode", DEFAULT_PERMISSION_MODE)
    if permission_mode not in PERMISSION_MODES:
        raise ManifestError(f"permission_mode must be one of {', '.join(PERMISSION_MODES)}")

    plugins = []
    for entry in _tables(doc, "plugin"):
        options = entry.get("options", {})
        if (set(entry) - {"options"}) not in ({"dir"}, {"id"}):
            raise ManifestError("each [[plugin]] needs exactly one of dir or id, and may have options")
        if not isinstance(options, dict) or not all(isinstance(k, str) and isinstance(v, str) and "\n" not in v
                                                    for k, v in options.items()):
            raise ManifestError("a [[plugin]]'s options must be a table of single-line strings")
        options = tuple(sorted(options.items()))
        if "dir" in entry:
            plugins.append(Plugin(dir=_path(entry["dir"], here, "plugin dir"), options=options))
        else:
            ident = entry["id"]
            if not isinstance(ident, str) or ident.count("@") != 1 or ident.startswith("@") or ident.endswith("@"):
                raise ManifestError(f"plugin id {ident!r} must look like name@marketplace")
            plugins.append(Plugin(id=ident, options=options))

    marketplaces = []
    for entry in _tables(doc, "marketplace"):
        if set(entry) != {"source"} or not isinstance(entry["source"], str) or not entry["source"]:
            raise ManifestError("each [[marketplace]] needs a source and nothing else")
        marketplaces.append(entry["source"])

    limit = doc.get("unasked_turns_a_day", DEFAULT_UNASKED_TURNS_A_DAY)
    if type(limit) is not int or limit < 0:
        raise ManifestError("unasked_turns_a_day must be a whole number, 0 or more")
    tell = doc.get("tell")
    if tell is not None and (not isinstance(tell, str) or not tell.strip()):
        raise ManifestError("tell must be a command")
    try:
        silent_after_s = times.seconds(doc["silent_after"]) if "silent_after" in doc else None
    except (ValueError, AttributeError) as exc:
        raise ManifestError(f"silent_after: {exc}") from exc
    allowances = {}
    for key, default in (("may", MAY), ("needs_a_yes", NEEDS_A_YES)):
        allowances[key] = tuple(doc.get(key, default)) if isinstance(doc.get(key, []), list) else ("",)
        if not all(isinstance(line, str) and line.strip() for line in allowances[key]):
            raise ManifestError(f"{key} must be a list of sentences")

    return Agent(name=name, manifest=path, workdir=workdir, config_dir=config_dir, model=model, env=env,
                 claude_args=tuple(claude_args), permission_mode=permission_mode, plugins=tuple(plugins),
                 marketplaces=tuple(marketplaces), own_time=_own_time(doc["own_time"]) if "own_time" in doc else None,
                 unasked_turns_a_day=limit, tell=tell, silent_after_s=silent_after_s, **allowances)


def _own_time(table) -> OwnTime:
    if not isinstance(table, dict) or "every" not in table or set(table) - {"every", "quiet", "between", "show"}:
        raise ManifestError("[own_time] needs every, and may have quiet, between and show")
    show, between = table.get("show", []), table.get("between", ["00:00", "00:00"])
    if not isinstance(show, list) or not all(isinstance(c, str) and c for c in show):
        raise ManifestError("own_time's show must be a list of commands")
    try:
        opens, closes = (time.strptime(t, "%H:%M") for t in between)
        return OwnTime(every_s=times.seconds(table["every"]), quiet_s=times.seconds(table.get("quiet", "15m")),
                       opens_s=opens.tm_hour * 3600 + opens.tm_min * 60, closes_s=closes.tm_hour * 3600 + closes.tm_min * 60,
                       show=tuple(show))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ManifestError('own_time is written like every = "4h", quiet = "15m", between = ["09:00", "22:00"]: '
                            f"{exc}") from exc


def _tables(doc: dict, key: str) -> list:
    value = doc.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ManifestError(f"{key} must be written as [[{key}]] tables")
    return value


def render_default(*, workdir: Optional[str], config_dir: Optional[str], model: Optional[str]) -> str:
    lines = []
    if workdir:
        lines.append(f"workdir = {json.dumps(str(workdir))}")
    if config_dir:
        lines.append(f"config_dir = {json.dumps(str(config_dir))}")
    if model:
        lines.append(f"model = {json.dumps(model)}")
    return "\n".join(lines) + ("\n" if lines else "")


def add(home: Home, name: str, text: str) -> Agent:
    """Register an agent from manifest text. It is checked first and written whole, so nothing
    ever reads half a manifest, and an agent that is already registered is left alone."""
    check_name(name)
    directory = agent_dir(home, name)
    path = directory / MANIFEST
    if path.exists():
        raise ManifestError(f"agent {name} is already registered ({path})")
    agent = parse(name, path, text)
    directory.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(MANIFEST + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)
    return agent


def remove(home: Home, name: str) -> None:
    """Unregister an agent. Its directory stays, with the sessions in it, so registering it again
    brings the same conversations back."""
    path = agent_dir(home, name) / MANIFEST
    try:
        path.unlink()
    except FileNotFoundError:
        raise ManifestError(f"agent {name} is not registered") from None


@dataclass
class PluginState:
    declared: str
    loaded: bool
    detail: str = ""


def plugin_states(agent: Agent, installed: Optional[list], problem: Optional[str]) -> list:
    """Whether each declared plugin will load, given what is installed (None when that could not be
    found out, with ``problem`` saying why)."""
    states = []
    have = {p["id"] for p in installed or []}
    for plugin in agent.plugins:
        if plugin.dir is not None:
            ok = (plugin.dir / ".claude-plugin" / "plugin.json").is_file()
            states.append(PluginState(plugin.label, ok, "" if ok else f"no .claude-plugin/plugin.json in {plugin.dir}"))
        elif installed is None:
            states.append(PluginState(plugin.label, False, problem or "installed plugins unknown"))
        elif plugin.id in have:
            states.append(PluginState(plugin.label, True))
        else:
            states.append(PluginState(plugin.label, False,
                                      f"not installed in {agent.config_dir}; run: hearth agent install {agent.name}"))
    return states
