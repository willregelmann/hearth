"""Times and lengths of time, as people write and read them."""
import re
import time

_PART = re.compile(r"(\d+(?:\.\d+)?)([smhd])")
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def seconds(text: str) -> float:
    """``90s``, ``30m``, ``2h``, ``1d``, or a run of them such as ``1h30m``."""
    rest, total = text.strip().lower(), 0.0
    while rest or not total:
        part = _PART.match(rest)
        if not part:
            raise ValueError(f"cannot read {text!r} as a length of time: use 90s, 30m, 2h, 1d, or 1h30m")
        total += float(part.group(1)) * _UNITS[part.group(2)]
        rest = rest[part.end():]
    return total


def stamp(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def duration(seconds: float) -> str:
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h {s % 3600 // 60}m"
    return f"{s // 86400}d {s % 86400 // 3600}h"
