"""Where Hearth keeps its state, and the few settings that are Hearth's own rather than an agent's."""
import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Mapping, Optional


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    claude: Optional[str] = None
    tick_s: float = 1.0              # how often a due wake, and a session that has gone, are looked for
    retry_s: float = 30.0            # the first delay after a failure; it doubles with each in a row
    retry_max_s: float = 1800.0
    start_timeout_s: float = 90.0    # how long a session may take to come up
    settled_s: float = 60.0          # how long it must stay up before it counts as back
    quiet_s: float = 300.0           # how long nothing must have happened in a session before it is replaced
    check_turn_s: float = 1800.0     # how long a turn may go on before its session is asked whether it still does

    sign_in_s: float = 600.0         # how often an agent's sign-in is looked at

    def delay(self, tries: int) -> float:
        """How long to wait after the ``tries``-th failure in a row."""
        return min(self.retry_s * 2 ** min(max(tries, 1) - 1, 30), self.retry_max_s)


class Home:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser().absolute()

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Home":
        if env.get("HEARTH_HOME"):
            return cls(Path(env["HEARTH_HOME"]))
        try:
            return cls(Path.home() / ".hearth")
        except (RuntimeError, KeyError) as exc:
            raise ConfigError("there is no home directory to keep Hearth's state in: set HEARTH_HOME") from exc

    @property
    def db(self) -> Path:
        return self.root / "hearth.db"

    @property
    def lock(self) -> Path:
        return self.root / "keep.lock"

    @property
    def agents(self) -> Path:
        return self.root / "agents"

    def ensure(self) -> None:
        # Wakes' notes and the agents' settings are in here; nobody else needs to see them.
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.agents.mkdir(exist_ok=True)

    def config(self, env: Mapping[str, str] = os.environ) -> Config:
        """``config.toml`` in the home, with ``HEARTH_CLAUDE`` overriding where the claude program is."""
        values: dict = {}
        path = self.root / "config.toml"
        if path.exists():
            try:
                values = tomllib.loads(path.read_text())
            except (OSError, tomllib.TOMLDecodeError) as exc:
                raise ConfigError(f"{path}: {exc}") from exc
        unknown = sorted(set(values) - {f.name for f in fields(Config)})
        if unknown:
            raise ConfigError(f"{path}: unknown setting {', '.join(unknown)}")
        try:
            config = Config(**values)
        except TypeError as exc:
            raise ConfigError(f"{path}: {exc}") from exc
        if env.get("HEARTH_CLAUDE"):
            config = Config(**{**values, "claude": env["HEARTH_CLAUDE"]})
        return config
