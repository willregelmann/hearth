"""What Hearth reports about its agents (docs/interfaces/STATUS.md). It only reads."""
import sqlite3
from typing import Optional

from hearth import agent as agents
from hearth import conversation, deliver, keep, own_time, page, tell, wake
from hearth.claude import Claude, ClaudeError
from hearth.db import opened
from hearth.home import Config, Home
from hearth.times import duration, stamp

RECENT_TURNS = 10


def report(home: Home, config: Config, now: float) -> dict:
    with opened(home) as conn:
        return {"kept": keep.is_kept(home), "agents": [_agent(home, config, conn, name, now) for name in _names(home, conn)]}


def _names(home: Home, conn: sqlite3.Connection) -> list:
    """Every registered agent, and any that isn't but is still owed something."""
    return sorted({*agents.names(home), *(w["agent"] for w in wake.listing(conn))})


def _agent(home: Home, config: Config, conn: sqlite3.Connection, name: str, now: float) -> dict:
    out: dict = {"name": name, "registered": agents.exists(home, name), "problem": None, "plugins": [], "page": None,
                 "own_time": None}
    if out["registered"]:
        try:
            agent = agents.load(home, name)
            out["plugins"] = _plugins(home, config, agent)
            out["page"] = {"path": str(page.path(agent)), "unseen": max(0, len(page.read(agent)) - page.LIMIT)}
            given = own_time.last(conn, name)
            out["own_time"] = agent.own_time and {"every_s": agent.own_time.every_s, "last": given and given["started_at"]}
        except agents.ManifestError as exc:
            out["problem"] = str(exc)
    main = conversation.main(conn, name)
    main_id = main["session_id"] if main else None
    running = conversation.running(conn, name)
    main_row = next((r for r in running if r["session_id"] == main_id), None)
    out["main"] = {"session": main_id, "running": main_row is not None,
                   "lacks": conversation.lacks(main_row) if main_row else None,
                   "problem": main["problem"] if main else None, "retry_at": main["retry_at"] if main and (main["retry_at"] or 0) > now else None}
    out["problems"] = [{"kind": p["kind"], "since": p["since"], "over_at": p["over_at"], "text": p["text"],
                        "told_at": p["told_at"], "failure": p["failure"]} for p in tell.of(conn, name)]
    out["beside"] = [{"session": r["session_id"], "since": r["started_at"]} for r in running if r["session_id"] != main_id]
    spent = deliver.is_spent(conn, home, name, now)
    out["unasked_turns_today"] = {"had": conversation.unasked_today(conn, name, now), "spent": spent}
    unreached = ("the main conversation is not running" if main_row is None else
                 None if conversation.is_monitored(main_row) else "nothing reaches the main conversation now")
    rests_until = conversation.rests_until(conn, name, config.delay)
    out["wakes"] = [{"id": w["id"], "source": w["source"], "session": w["session_id"], "state": w["state"],
                     "attempts": w["attempts"], "why": waiting(w, unreached, spent, rests_until, now)}
                    for w in wake.listing(conn, agent=name)]
    out["turns"] = [{"session": t["session_id"], "started_at": t["started_at"], "ended_at": t["ended_at"],
                     "outcome": t["outcome"], "begun_by": t["begun_by"], "woken_by": t["woken_by"]}
                    for t in conversation.recent_turns(conn, name, RECENT_TURNS)]
    return out


def _plugins(home: Home, config: Config, agent: agents.Agent) -> list:
    try:
        installed, problem = Claude(agent, home, config).installed_plugins(), None
    except ClaudeError as exc:
        installed, problem = None, str(exc)
    return [{"plugin": s.declared, "loads": s.loaded, "detail": s.detail}
            for s in agents.plugin_states(agent, installed, problem)]


def waiting(w: sqlite3.Row, unreached: Optional[str], spent: bool, rests_until: float, now: float) -> str:
    """Why a wake isn't done."""
    if w["state"] == wake.RUNNING:
        return "shown to a turn that is running"
    if (w["not_before"] or 0) > now:
        return f"due {stamp(w['not_before'])}"
    if (w["held_until"] or 0) > now:
        return f"its last turn did not finish; shown again after {stamp(w['held_until'])}"
    if spent:
        return "due; the agent has had its turns for today, so it waits for tomorrow"
    if rests_until > now:
        return f"due; the agent's last turn failed, so the next one is given after {stamp(rests_until)}"
    return f"due; {unreached or 'waiting for a turn to take it'}"


def render(report: dict) -> str:
    lines = ["hearth keep is running" if report["kept"] else
             "hearth keep is NOT running: nothing brings an agent's main conversation back"]
    for a in report["agents"]:
        main = a["main"]
        lines += ["", a["name"] + ("" if a["registered"] else " (not registered)")]
        if a["problem"]:
            lines.append(f"  manifest: {a['problem']}")
        lines.append(f"  main conversation: {'running' if main['running'] else 'NOT RUNNING'}"
                     + (f"  {main['session']}" if main["session"] else ""))
        if main["lacks"]:
            lines.append(f"    BUT {main['lacks']}. It is started again once it has been quiet for a while")
        if main["problem"] and not main["running"]:
            lines.append(f"    {main['problem']}")
        if main["retry_at"] and not main["running"]:
            lines.append(f"    next try at {stamp(main['retry_at'])}")
        for p in a["problems"]:
            lines.append(f"  PROBLEM since {stamp(p['since'])}" + (f", over since {stamp(p['over_at'])}" if p["over_at"] else "")
                         + f": {p['text']}")
            if p["failure"]:
                lines.append(f"    the owner could NOT BE TOLD, the command failed: {p['failure']}")
        lines += [f"  beside it: {b['session']} since {stamp(b['since'])}" for b in a["beside"]]
        if a["page"] and a["page"]["unseen"]:
            lines.append(f"  page {a['page']['path']}: too long, so its last {a['page']['unseen']} characters are never shown")
        if a["own_time"]:
            lines.append(f"  time of its own: every {duration(a['own_time']['every_s'])}, last "
                         + (stamp(a["own_time"]["last"]) if a["own_time"]["last"] else "never"))
        lines.append(f"  turns nobody typed today: {a['unasked_turns_today']['had']}"
                     + (", which is ALL IT GETS" if a["unasked_turns_today"]["spent"] else ""))
        lines += [f"  plugin {p['plugin']}: " + ("loads" if p["loads"] else f"DOES NOT LOAD: {p['detail']}")
                  for p in a["plugins"]]
        lines += [f"  wake {w['id']} from {w['source']}: {w['why']}" for w in a["wakes"]]
        for t in a["turns"]:
            took = f", {duration(t['ended_at'] - t['started_at'])}" if t["ended_at"] else ""
            lines.append(f"  turn {stamp(t['started_at'])}: {t['outcome'] or 'running'}{took}"
                         + (f", begun by {t['begun_by']}" if t["begun_by"] else "")
                         + (f" from {t['woken_by']}" if t["woken_by"] else ""))
    if not report["agents"]:
        lines.append("no agents are registered: hearth agent add NAME")
    return "\n".join(lines)
