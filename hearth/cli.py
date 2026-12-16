"""The ``hearth`` command, and the ``agent`` command that joins one (docs/interfaces/COMMANDS.md)."""
import argparse
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime

from hearth import agent as agents
from hearth import deliver, hook, keep, page, status, wake
from hearth.claude import PLUGIN_DIR, Claude, ClaudeError
from hearth.db import opened, transaction
from hearth.home import ConfigError, Home
from hearth.telemetry import Telemetry


class CommandError(Exception):
    pass


_DELAY = re.compile(r"(\d+(?:\.\d+)?)([smhd])")
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_delay(text: str) -> float:
    """``90s``, ``30m``, ``2h``, ``1d``, or a run of them such as ``1h30m``."""
    rest, total = text.strip().lower(), 0.0
    if not rest:
        raise CommandError("a delay is a number with a unit: 90s, 30m, 2h, 1d, or 1h30m")
    while rest:
        m = _DELAY.match(rest)
        if not m:
            raise CommandError(f"cannot read {text!r} as a delay: use 90s, 30m, 2h, 1d, or 1h30m")
        total += float(m.group(1)) * _UNITS[m.group(2)]
        rest = rest[m.end():]
    return total


def parse_time(text: str) -> float:
    """An ISO 8601 time (local time when it names no zone), or seconds since the epoch."""
    try:
        return float(text)
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        raise CommandError(f"cannot read {text!r} as a time: use ISO 8601, such as 2026-01-31T09:00:00Z") from None


# Commands ------------------------------------------------------------------------------------------

def cmd_keep(args, home: Home) -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    telemetry = Telemetry.from_env()
    try:
        keep.Keeper(home, home.config(), telemetry=telemetry).run(stop)
    except BlockingIOError:
        raise CommandError(f"another hearth keep is running for {home.root}") from None
    finally:
        telemetry.shutdown()
    return 0


def cmd_agent_add(args, home: Home) -> int:
    if args.manifest:
        text = sys.stdin.read() if args.manifest == "-" else open(args.manifest).read()
    else:
        text = agents.render_default(workdir=args.workdir, config_dir=args.config_dir, model=args.model)
    seed = open(args.page).read() if args.page else page.SEED.format(name=args.name)
    agent = agents.add(home, args.name, text)
    try:
        page.begin(agent, seed)
    except FileExistsError:
        print(f"{agent.name} already has a page, {page.path(agent)}, and keeps it")
    print(f"registered {agent.name} ({agent.manifest})")
    if not keep.is_kept(home):
        print("hearth keep is not running, so nothing keeps its main conversation going yet")
    return 0


def cmd_agent_remove(args, home: Home) -> int:
    agent = agents.load(home, args.name)
    agents.remove(home, args.name)
    keep.Keeper(home, home.config()).put_down(agent)
    print(f"removed {args.name} and stopped its main conversation; its directory, conversations and wakes are kept")
    return 0


def cmd_agent_list(args, home: Home) -> int:
    rows = []
    for name in agents.names(home):
        try:
            agent = agents.load(home, name)
            rows.append({"name": name, "manifest": str(agent.manifest), "error": None})
        except agents.ManifestError as exc:
            rows.append({"name": name, "manifest": str(agents.agent_dir(home, name) / agents.MANIFEST),
                         "error": str(exc)})
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("no agents are registered")
    for r in rows:
        print(f"{r['name']}  {r['manifest']}" + (f"  INVALID: {r['error']}" if r["error"] else ""))
    return 0


def cmd_agent_reload(args, home: Home) -> int:
    """A session keeps the options it was started with, so a manifest applies by bringing it back."""
    agent = agents.load(home, args.name)
    session_id = keep.Keeper(home, home.config()).restart(agent)
    print(f"{agent.name}'s main conversation is running with its manifest as it is now ({session_id})")
    return 0


def cmd_agent_install(args, home: Home) -> int:
    agent = agents.load(home, args.name)
    claude = Claude(agent, home, home.config())
    claude_path, env = claude.program, claude.env
    agent.prepare()
    failed = 0

    def run(*argv: str) -> str:
        done = subprocess.run([claude_path, "plugin", *argv, "--json"], capture_output=True, text=True, env=env,
                              stdin=subprocess.DEVNULL, timeout=600)
        message = ""
        for line in reversed(done.stdout.splitlines()):
            try:
                message = json.loads(line).get("message", "")
                break
            except (ValueError, AttributeError):
                continue
        if done.returncode != 0:
            raise CommandError(message or f"claude plugin {argv[0]} exited {done.returncode}")
        return message

    for source in agent.marketplaces:
        try:
            print(f"marketplace {source}: {run('marketplace', 'add', source) or 'ok'}")
        except (CommandError, OSError, subprocess.SubprocessError) as exc:
            failed += 1
            print(f"marketplace {source}: FAILED: {exc}")
    for plugin in agent.plugins:
        if plugin.id:
            try:
                print(f"plugin {plugin.id}: {run('install', plugin.id) or 'ok'}")
            except (CommandError, OSError, subprocess.SubprocessError) as exc:
                failed += 1
                print(f"plugin {plugin.id}: FAILED: {exc}")
        elif (plugin.dir / ".claude-plugin" / "plugin.json").is_file():
            print(f"plugin {plugin.dir}: a directory, loaded as it is")
        else:
            failed += 1
            print(f"plugin {plugin.dir}: FAILED: no .claude-plugin/plugin.json there")
    for plugin in agent.plugins:
        if not plugin.options:
            continue
        config_id = plugin.config_id()
        if config_id is None:
            failed += 1
            print(f"plugin {plugin.label}: options FAILED: its plugin.json has no name to keep them under")
            continue
        where = ["--plugin-dir", str(plugin.dir)] if plugin.dir else []
        done = subprocess.run([claude_path, *where, "plugin", "configure", config_id, "--values-stdin"],
                              input=json.dumps(dict(plugin.options)), capture_output=True, text=True, env=env,
                              timeout=120)
        if done.returncode == 0:
            print(f"plugin {plugin.label}: options set ({', '.join(k for k, _ in plugin.options)})")
        else:
            failed += 1
            reason = (done.stderr or done.stdout).strip().splitlines()[-1:] or [f"exited {done.returncode}"]
            print(f"plugin {plugin.label}: options FAILED: {reason[0]}")
    return 1 if failed else 0


def cmd_wake(args, home: Home) -> int:
    me = os.environ.get("HEARTH_AGENT")
    if args.action == "list":
        return _wake_list(args, home)
    if args.action == "cancel":
        if args.id is None or not args.reason:
            raise CommandError("say which wake to cancel, and why: hearth wake cancel ID --reason '...'")
        with opened(home) as conn, transaction(conn):
            wake.cancel(conn, args.id, time.time(), reason=args.reason, by=me or "operator", agent=me)
        print(f"cancelled wake {args.id}")
        return 0
    agent = args.agent or me
    if not agent:
        raise CommandError("which agent? give --agent, or run this inside one of Hearth's sessions")
    if not agents.exists(home, agent):
        raise CommandError(f"no agent {agent} is registered")
    if args.delay and args.at:
        raise CommandError("give --in or --at, not both")
    now, key = time.time(), args.key or str(uuid.uuid4())
    not_before = now + parse_delay(args.delay) if args.delay else parse_time(args.at) if args.at else None
    session_id = args.session or (os.environ.get("CLAUDE_CODE_SESSION_ID") if agent == me else None)
    source, traceparent = args.source or me or "cli", os.environ.get("TRACEPARENT", "")
    wake.check_fields(source, key, args.note)
    with opened(home) as conn, transaction(conn):
        wake_id, duplicate = wake.accept(
            conn, agent=agent, session_id=session_id, source=source, key=key, idem=key, note=args.note,
            raised_by=me, not_before=not_before, now=now,
            traceparent=traceparent if wake.TRACEPARENT_RE.match(traceparent) else None)
    if duplicate:
        print(f"already accepted as wake {wake_id}; nothing new was raised")
    else:
        print(f"accepted wake {wake_id} for {agent}" + (f", not before {deliver.stamp(not_before)}" if not_before else ""))
    return 0


def _wake_list(args, home: Home) -> int:
    me = os.environ.get("HEARTH_AGENT")
    if me and args.agent not in (None, me):
        raise CommandError(f"an agent lists only its own wakes, and this is a session of {me}")
    with opened(home) as conn:
        wakes = [dict(w) for w in wake.listing(conn, agent=args.agent or me, **({"states": wake.STATES} if args.all else {}))]
    if args.json:
        print(json.dumps(wakes, indent=2))
        return 0
    if not wakes:
        print("no wakes")
    for w in wakes:
        line = f"{w['id']:>5}  {w['state']:<8} {w['agent']}  {w['source']}  {w['key']}  set by {w['raised_by'] or w['source']}"
        if w["not_before"]:
            line += f"  not before {deliver.stamp(w['not_before'])}"
        if w["cancel_reason"]:
            line += f"  cancelled by {w['canceled_by']}: {w['cancel_reason']!r}"
        print(line + deliver.note(w))
    return 0


def cmd_status(args, home: Home) -> int:
    report = status.report(home, home.config(), time.time())
    print(json.dumps(report, indent=2) if args.json else status.render(report))
    return 0


def cmd_plugin_dir(args, home: Home) -> int:
    print(PLUGIN_DIR)
    return 0


def cmd_hook(args, home: Home) -> int:
    return hook.run(sys.stdin.read(), os.environ, args.part)


def cmd_watch(args, home: Home) -> int:
    deliver.watch(home, home.config(), os.environ, lambda line: print(line, flush=True))
    return 0


def cmd_join(args, home: Home) -> int:
    agent, config = agents.load(home, args.name), home.config()
    claude = Claude(agent, home, config)
    if args.here:
        agent.prepare()
        claude.interactive(claude.options(main=False))
    keeper = keep.Keeper(home, config)
    session_id = keeper.restart(agent, anew=True) if args.new else keeper.bring_up(agent)
    jobs = claude.job_ids(session_id)
    if not jobs:
        raise CommandError(f"{agent.name}'s main conversation is open in a terminal of its own, not in the "
                           "background, so it can't be joined from here")
    claude.attach(jobs[0])
    return 0


# Parser --------------------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hearth", description="Keeps Claude Code agents running, each in one conversation.")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    sub.add_parser("keep", help="keep every agent's main conversation running, in the foreground").set_defaults(fn=cmd_keep)

    agent_p = sub.add_parser("agent", help="register and manage agents")
    asub = agent_p.add_subparsers(dest="agent_command", required=True, metavar="action")
    add = asub.add_parser("add", help="register an agent")
    add.add_argument("name")
    add.add_argument("--manifest", help="a manifest file to register, or - for standard input")
    add.add_argument("--workdir")
    add.add_argument("--config-dir")
    add.add_argument("--model")
    add.add_argument("--page", metavar="FILE", help="what the agent's page starts with")
    add.set_defaults(fn=cmd_agent_add)
    rm = asub.add_parser("remove", help="unregister an agent")
    rm.add_argument("name")
    rm.set_defaults(fn=cmd_agent_remove)
    ls = asub.add_parser("list", help="list the registered agents")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(fn=cmd_agent_list)
    rl = asub.add_parser("reload", help="restart an agent's main conversation with its manifest as it is now")
    rl.add_argument("name")
    rl.set_defaults(fn=cmd_agent_reload)
    ins = asub.add_parser("install", help="install an agent's declared plugins")
    ins.add_argument("name")
    ins.set_defaults(fn=cmd_agent_install)

    wk = sub.add_parser("wake", help="raise a wake, or: wake list, wake cancel ID")
    wk.add_argument("action", nargs="?", choices=["list", "cancel"])
    wk.add_argument("id", nargs="?", type=int)
    wk.add_argument("--agent", help="default: $HEARTH_AGENT")
    wk.add_argument("--session", help="the id of the session it is for; default: yours when you are waking "
                                       "yourself, otherwise the agent's main conversation")
    wk.add_argument("--source", help="the label the wake carries; default: your name, or cli")
    wk.add_argument("--key", help="what makes this wake the same wake if it is raised again")
    wk.add_argument("--note")
    wk.add_argument("--reason", help="with cancel: why the wake is no longer wanted")
    wk.add_argument("--in", dest="delay", metavar="DELAY", help="not before this long from now, such as 30m")
    wk.add_argument("--at", metavar="TIME", help="not before this time (ISO 8601)")
    wk.add_argument("--all", action="store_true", help="with list: include finished and cancelled wakes")
    wk.add_argument("--json", action="store_true", help="with list: JSON")
    wk.set_defaults(fn=cmd_wake)

    st = sub.add_parser("status", help="show each agent, what it is doing and what is wrong")
    st.add_argument("--json", action="store_true")
    st.set_defaults(fn=cmd_status)

    sub.add_parser("plugin-dir", help="print where Hearth's Claude Code plugin is").set_defaults(fn=cmd_plugin_dir)

    hk = sub.add_parser("hook", help="run by the plugin's hooks")
    hk.add_argument("part", nargs="?", choices=sorted(hook.PARTS))
    hk.set_defaults(fn=cmd_hook)
    sub.add_parser("watch", help="run by the plugin's monitor").set_defaults(fn=cmd_watch)
    return p


def build_join_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agent", description="Join an agent's main conversation. Leaving doesn't stop it.")
    p.add_argument("name")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--here", action="store_true",
                     help="open another session as the agent in this folder, beside the main one")
    how.add_argument("--new", action="store_true", help="begin a new main conversation and join that")
    p.set_defaults(fn=cmd_join)
    return p


def _run(parser: argparse.ArgumentParser, argv) -> int:
    args = parser.parse_args(argv)
    try:
        return args.fn(args, Home.from_env())
    except (CommandError, agents.ManifestError, ConfigError, ClaudeError, keep.NotKept, wake.WakeError) as exc:
        print(f"{parser.prog}: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"{parser.prog}: {exc.filename + ': ' if exc.filename else ''}{exc.strerror or exc}", file=sys.stderr)
    return 1


def main(argv=None) -> int:
    return _run(build_parser(), argv)


def join(argv=None) -> int:
    return _run(build_join_parser(), argv)
