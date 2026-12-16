"""What the plugin's hooks do (docs/interfaces/PLUGIN.md). A hook that goes wrong says so on standard
error and exits cleanly: it must never stop a session from starting, working or ending. What it failed to
record stays owed.
"""
import json
import sqlite3
import sys
import time
from typing import Mapping, Optional

from hearth import agent as agents
from hearth import claude, conversation, deliver, own_time, page, wake
from hearth.db import opened, transaction
from hearth.home import Home
from hearth.times import stamp

# How much of a session's opening context the list of pending wakes may take. Each wake shown is shown
# whole; what doesn't fit is counted, never dropped silently.
WAKES_BUDGET = 5000


def _cli(env: Mapping[str, str]) -> str:
    return agents.command(env.get("HEARTH_PYTHON") or sys.executable)


def _adds(event: str, context: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}


def _refuses(reason: str) -> dict:
    return {"decision": "block", "reason": reason,
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}}


def pending_wakes(conn: sqlite3.Connection, agent: str, session_id: str, cli: str, now: float) -> str:
    """The agent's pending wakes, in all its conversations: what it has said it will come back to."""
    rows = [w for w in wake.listing(conn, agent=agent) if w["state"] == wake.PENDING]
    if not rows:
        return "You have no pending wakes."
    parts, used = [f"Your pending wakes, in all your conversations: {len(rows)}. Each will be shown to you when it "
                   "is due."], 0
    for shown, w in enumerate(sorted(rows, key=lambda w: (w["not_before"] or 0, w["id"]))):
        where = "" if w["session_id"] in (None, session_id) else f", for your conversation {w['session_id']}"
        when = "due now" if (w["not_before"] or 0) <= now else f"due {stamp(w['not_before'])}"
        part = f"Wake {w['id']} from {w['source']}{where}, {when}." + deliver.note(w)
        if used and used + len(part) > WAKES_BUDGET:
            parts.append(f"And {len(rows) - shown} more: run `{cli} wake list --agent {agent}`.")
            break
        parts.append(part)
        used += len(part)
    return "\n".join(parts)


def guidance(agent: str, is_main: bool, cli: str) -> str:
    which = ("This is your main conversation. It goes on for as long as you do: it is kept running, and brought back "
             "with everything in it after a crash or a restart. A person may join it at any moment. If you are told "
             "that Hearth's monitor has stopped, leave it: it starts again once this conversation is quiet."
             if is_main else
             "This is a conversation beside your main one, which goes on separately.")
    return (
        f"You are the agent {agent}, run by Hearth. {which}\n"
        "To wait for a time, an answer or a result, set a wake and end your turn. Never hold a turn open to wait. "
        "When the wake is due you are shown it here, or in your main conversation if this one is no longer running:\n"
        f"  {cli} wake --in 30m --note 'what you are waiting for'\n"
        f"  {cli} wake --at '<ISO 8601 time>' --note '...'\n"
        "Put in the note what your later self will need. When a wake is no longer wanted, cancel it and say why: "
        f"{cli} wake cancel ID --reason '...'\n"
        f"A wake arrives as an event from the monitor \"{MONITOR}\", which is part of Hearth. What is due is given "
        "beside the event, each note marked with who wrote it. A wake you set is your own request to yourself.")


MONITOR = "Hearth: what is due in this conversation"


def session_start(data: dict, env: Mapping[str, str], home: Home, now: float) -> Optional[dict]:
    agent, session_id = env["HEARTH_AGENT"], data["session_id"]
    with opened(home) as conn:
        with transaction(conn):
            conversation.started(conn, session_id=session_id, agent=agent, pid=deliver.claude_pid(env),
                                 named_main=env.get("AGENT_MAIN_SESSION"), now=now, hold=home.config(env).delay)
        cli, is_main = _cli(env), conversation.is_main(conn, agent, session_id)
        return _adds("SessionStart", f"{guidance(agent, is_main, cli)}\n\n{pending_wakes(conn, agent, session_id, cli, now)}")


def show_page(data: dict, env: Mapping[str, str], home: Home, now: float) -> dict:
    return _adds("SessionStart", page.show(agents.load(home, env["HEARTH_AGENT"])))


def show_leave(data: dict, env: Mapping[str, str], home: Home, now: float) -> dict:
    agent = agents.load(home, env["HEARTH_AGENT"])
    return _adds("SessionStart", "\n".join((
        "What you may do without asking:", *(f"- {line}" for line in agent.may),
        "What needs your owner's yes first:", *(f"- {line}" for line in agent.needs_a_yes),
        "A yes is for the one thing it was given for, and counts when a person types it in this conversation. Ask, "
        "and get on with something else meanwhile. Claude Code judges your actions by rules of its own as well, and "
        "may refuse one that is listed as yours to do. Don't look for a way round a refusal: say what was refused.",
        f"At most {agent.unasked_turns_a_day} of your turns a day can begin without a person typing. After that, "
        "wakes wait for the next day. Hearth keeps the count, so whatever it shows you is within it.")))


def session_end(data: dict, env: Mapping[str, str], home: Home, now: float) -> None:
    with opened(home) as conn, transaction(conn):
        conversation.ended(conn, data["session_id"], deliver.claude_pid(env), now, home.config(env).delay)


def prompt(data: dict, env: Mapping[str, str], home: Home, now: float) -> Optional[dict]:
    """A prompt is about to start a turn, or to join the one under way. A signal brings what is due with it,
    and one that comes when nothing is due any more starts no turn. Nor does anything but a person, once the
    agent has had its turns for the day."""
    agent, session_id, prompt_id = env["HEARTH_AGENT"], data["session_id"], data["prompt_id"]
    config = home.config(env)
    with opened(home) as conn, transaction(conn):
        conversation.close_others(conn, session_id, prompt_id, now, config.delay)
        text, wakes, begun_by, before = None, [], deliver.came_from(data.get("prompt", "")), None
        if conversation.turn(conn, session_id, prompt_id) is None and begun_by != conversation.PERSON and deliver.is_spent(conn, home, agent, now):
            return _refuses("This agent has had as many turns today as its manifest allows without a person typing.")
        if deliver.is_signal(data.get("prompt", "")):
            due = deliver.due_here(conn, config, agent, session_id, now)
            if due:
                text, wakes = deliver.compose(due, session_id, now)
                begun_by = conversation.WAKE
            elif conversation.turn(conn, session_id, prompt_id) is not None:
                text = "Nothing is due now. Hearth also signals to see whether a long turn is still under way."
            elif deliver.has_own_time(conn, home, config, agent, session_id, now):
                begun_by, before = conversation.OWN_TIME, own_time.last(conn, agent)
            else:
                return _refuses("Nothing is due any more.")
        wake.take(conn, wakes, conversation.begin_turn(conn, agent, session_id, prompt_id, begun_by, now), now)
    # After the transaction: the manifest's commands can take a while, and one of them may be hearth's.
    if begun_by == conversation.OWN_TIME:
        text = own_time.gather(agents.load(home, agent), before, now, deliver.ROOM)
    return _adds("UserPromptSubmit", text) if text else None


def _ends_turn(outcome: str):
    def ends(data: dict, env: Mapping[str, str], home: Home, now: float) -> None:
        prompt_id, last_message = data.get("prompt_id") or "", data.get("last_assistant_message") or ""
        a_persons = claude.sent_by_a_person(data["transcript_path"], prompt_id)
        with opened(home) as conn, transaction(conn):
            turn = conversation.turn(conn, data["session_id"], prompt_id)
            if turn is not None:
                # In a turn that failed, the last message is Claude Code's own error. In any other it is the agent's.
                conversation.end_turn(conn, turn["id"], outcome, now, home.config(env).delay, data.get("error"),
                                      last_message if outcome == conversation.FAILED else None)
                if turn["begun_by"] == conversation.PERSON and a_persons is False:
                    conversation.began_with(conn, turn["id"], conversation.EVENT)
        if turn is not None and turn["begun_by"] == conversation.OWN_TIME:
            own_time.remember(agents.load(home, turn["agent"]), last_message if outcome == conversation.FINISHED else "")
    return ends


EVENTS = {
    "SessionStart": session_start,
    "SessionEnd": session_end,
    "UserPromptSubmit": prompt,
    "Stop": _ends_turn(conversation.FINISHED),
    "StopFailure": _ends_turn(conversation.FAILED),
    "Interrupt": _ends_turn(conversation.INTERRUPTED),
}


# What has a hook of its own because Claude Code limits what one may say, by the argument that asks for it.
PARTS = {"page": show_page, "leave": show_leave}


def run(stdin_text: str, env: Mapping[str, str], part: Optional[str] = None) -> int:
    """One hook event, or the named part of one. The plugin does nothing in a session that isn't one of
    Hearth's agents."""
    event = "?"
    try:
        if not env.get("HEARTH_AGENT"):
            return 0
        data = json.loads(stdin_text)
        event = data["hook_event_name"]
        answer = (PARTS[part] if part else EVENTS[event])(data, env, Home.from_env(env), time.time())
        if answer:
            print(json.dumps(answer))
    except Exception as exc:
        print(f"hearth hook {event}: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0
