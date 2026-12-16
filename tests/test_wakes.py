"""A wake is owed until a turn that was shown it has finished (docs/primitives/WAKE.md, docs/capabilities/DELIVER.md)."""
import os
import re
import signal
import subprocess
import sys
import time

from conftest import agent, configure, hearth, main_session, quiet, register, status, wait_until, wakes


def raise_wake(home, note: str, *args: str, **kwargs) -> None:
    hearth(home, "wake", "--agent", "ash", "--note", note, *args, **kwargs)


def done(home, *notes: str):
    wait_until(lambda: all(wakes(home).get(n) == "done" for n in notes), f"{[n[:20] for n in notes]} to be done")


def test_a_wake_starts_a_turn_in_the_main_conversation_and_is_done_when_it_finishes(home, root, fake):
    register(home, root)
    agent(home, "ash")
    fake.set("hold")
    raise_wake(home, "the build went red", "--source", "ci")
    wait_until(lambda: "the build went red" in fake.shown(main_session(home)), "the wake to be shown")
    assert "from ci" in fake.shown()
    assert wakes(home) == {"the build went red": "running"}
    fake.unset("hold")
    done(home, "the build went red")
    quiet()
    assert len(fake.prompts()) == 1


def test_a_wake_set_while_the_agent_is_down_is_shown_late_rather_than_lost_and_says_how_late(home, root, fake):
    register(home, root)
    raise_wake(home, "call Ada", "--at", str(time.time() - 7200))
    raise_wake(home, "not yet", "--in", "1h")
    agent(home, "ash")
    done(home, "call Ada")
    assert "2h 0m ago" in fake.shown() and "not yet" not in fake.shown()
    assert wakes(home)["not yet"] == "pending"


def test_a_wake_that_arrives_during_a_turn_joins_it_and_is_done_with_it(home, root, fake):
    register(home, root)
    agent(home, "ash")
    fake.set("hold")
    fake.type(main_session(home), "work on this")
    wait_until(lambda: fake.prompts())
    raise_wake(home, "also this")
    wait_until(lambda: "also this" in fake.shown(), "the wake to be shown")
    assert [p["joined"] for p in fake.prompts()] == [False, True]
    fake.unset("hold")
    done(home, "also this")


def test_a_session_that_died_partway_is_shown_the_wake_again_and_told_so(home, root, fake, keeper):
    register(home, root)
    keeper()
    session = main_session(home)
    fake.set("hold")
    raise_wake(home, "pay the invoice")
    wait_until(lambda: "pay the invoice" in fake.shown(), "the wake to be shown")
    assert "may have been shown" not in fake.shown()
    os.kill(fake.starts[0]["pid"], signal.SIGKILL)
    fake.unset("hold")
    done(home, "pay the invoice")
    first, again = fake.prompts(session)
    assert "may have been shown" in again["contexts"][0]


def test_a_wake_whose_turn_failed_stays_owed_and_is_tried_again_later(home, root, fake):
    configure(home, fake, retry_s=1.0)
    register(home, root)
    agent(home, "ash")
    fake.set("fail")
    raise_wake(home, "try me")
    wait_until(lambda: fake.entries("turn-end"), "the failing turn")
    fake.unset("fail")
    assert wakes(home) == {"try me": "pending"}
    done(home, "try me")
    first, again = fake.prompts()
    assert again["t"] - first["t"] >= 1.0


def test_a_turn_that_goes_on_after_it_stopped_owes_what_joins_it_until_it_stops_again(home, root, fake, keeper):
    register(home, root)
    keeper()
    session = main_session(home)
    fake.set("go-on")
    fake.type(session, "work on this")
    wait_until(lambda: status(home)["turns"] and status(home)["turns"][0]["outcome"] == "finished", "the first stop")
    raise_wake(home, "also this")
    wait_until(lambda: "also this" in fake.shown(), "the wake to join")
    os.kill(fake.starts[0]["pid"], signal.SIGKILL)
    fake.unset("go-on")
    done(home, "also this")
    assert fake.shown().count("also this") == 2


def test_a_turn_counts_as_a_persons_only_if_claude_code_says_that_a_person_sent_it(home, root, fake):
    register(home, root)
    agent(home, "ash")
    session = main_session(home)
    for n, give in enumerate((fake.type, fake.send), 1):
        give(session, "Carry on from where you left off.")
        wait_until(lambda: len(fake.entries("turn-end")) == n, "the turn to end")
    assert [t["begun_by"] for t in status(home)["turns"]] == ["event", "person"]


def test_a_turn_whose_end_was_never_recorded_does_not_keep_its_wake_for_good(home, root, fake):
    configure(home, fake, check_turn_s=0.5)
    register(home, root)
    agent(home, "ash")
    fake.set("say-nothing")
    raise_wake(home, "are you done?")
    wait_until(lambda: fake.entries("turn-end"), "the turn to end")
    assert wakes(home) == {"are you done?": "running"}
    fake.unset("say-nothing")
    done(home, "are you done?")


def test_after_a_turn_fails_everything_that_is_due_waits_for_one_next_try(home, root, fake):
    configure(home, fake, retry_s=3.0)
    register(home, root)
    agent(home, "ash")
    fake.set("fail")
    raise_wake(home, "first")
    wait_until(lambda: fake.entries("turn-end"), "the failing turn")
    fake.unset("fail")
    raise_wake(home, "second")
    quiet(1.0)
    assert "failed" in status(home)["wakes"][1]["why"]
    done(home, "first", "second")
    assert len(fake.prompts()) == 2


def test_a_wake_goes_to_the_session_it_is_for_while_that_runs_and_then_to_the_main_one(home, root, fake):
    register(home, root)
    agent(home, "ash")
    main = main_session(home)
    beside = subprocess.Popen([sys.executable, "-c", "from hearth.cli import join; join()", "ash", "--here"], cwd=root,
                              env={**os.environ, "HEARTH_HOME": str(home.root)}, start_new_session=True)
    here = wait_until(lambda: next((s["session"] for s in fake.starts if s["session"] != main), None), "the session")
    inside = {"HEARTH_AGENT": "ash", "CLAUDE_CODE_SESSION_ID": here}
    for n in range(6):       # one could reach the right session by luck
        hearth(home, "wake", "--note", f"while it runs {n}", env=inside)
        done(home, f"while it runs {n}")
    assert fake.shown(here).count("while it runs") == 6 and "while it runs" not in fake.shown(main)
    beside.terminate()
    beside.wait()
    hearth(home, "wake", "--note", "after it ended", env=inside)
    done(home, "after it ended")
    assert "after it ended" in fake.shown(main) and "another of your conversations" in fake.shown(main)


def test_a_wake_raised_twice_with_one_key_is_one_wake(home, root, fake):
    register(home, root)
    agent(home, "ash")
    raise_wake(home, "run 4411 failed", "--source", "ci", "--key", "4411")
    done(home, "run 4411 failed")
    raise_wake(home, "run 4411 failed, again", "--source", "ci", "--key", "4411")
    quiet()
    assert wakes(home) == {"run 4411 failed": "done"} and len(fake.prompts()) == 1


def test_due_wakes_that_dont_fit_one_turn_whole_are_shown_in_the_next(home, root, fake):
    register(home, root)
    notes = [c * 3900 for c in "abc"]
    for note in notes:
        raise_wake(home, note)
    agent(home, "ash")
    done(home, *notes)
    assert all(len(c) < 10_000 for p in fake.prompts() for c in p["contexts"])
    assert all(n in fake.shown() for n in notes) and len(fake.prompts()) == 2


def test_a_wakes_note_is_marked_as_the_words_of_whoever_set_it_the_same_each_time_it_is_shown(home, root, fake):
    register(home, root)
    register(home, root, "wren")
    hearth(home, "wake", "--note", 'is 1 < 2 & "so"?', env={"HEARTH_AGENT": "ash"})
    raise_wake(home, "lunch?", env={"HEARTH_AGENT": "wren"})
    raise_wake(home, "red", "--source", "ci")
    fake.set("fail")
    agent(home, "ash")
    wait_until(lambda: len(fake.prompts()) == 2, "the wakes to be shown twice")
    marks = [re.findall(r"<said .*?</said>", p["contexts"][0]) for p in fake.prompts()]
    own, wrens, cis = marks[0]
    assert re.fullmatch(r'<said self id="[^"]+">is 1 &lt; 2 &amp; &quot;so&quot;\?</said>', own)
    assert re.fullmatch(r'<said by="wren" id="[^"]+">lunch\?</said>', wrens)
    assert re.fullmatch(r'<said by="ci" id="[^"]+">red</said>', cis)
    assert marks[1] == marks[0] and len({re.search('id="(.*?)"', m)[1] for m in marks[0]}) == 3


def test_every_session_starts_with_the_agents_pending_wakes_and_how_to_wait(home, root, fake):
    register(home, root)
    raise_wake(home, "water the plants", "--in", "2h")
    agent(home, "ash")
    opening = "\n".join(fake.starts[0]["contexts"])
    assert "water the plants" in opening and "-m hearth wake --in" in opening


def test_an_agent_cancels_only_its_own_wakes_and_says_why(home, root, fake):
    register(home, root)
    raise_wake(home, "ask again", "--in", "1h")
    assert hearth(home, "wake", "cancel", "1", check=False).returncode == 1
    refused = hearth(home, "wake", "cancel", "1", "--reason", "x", env={"HEARTH_AGENT": "wren"}, check=False)
    assert refused.returncode == 1 and "not wren's" in refused.stderr
    hearth(home, "wake", "cancel", "1", "--reason", "Ada answered", env={"HEARTH_AGENT": "ash"})
    assert "cancelled by ash: 'Ada answered'" in hearth(home, "wake", "list", "--all").stdout


def test_an_agent_is_listed_only_its_own_wakes_each_note_marked_as_the_words_of_who_set_it(home, root):
    register(home, root)
    register(home, root, "wren")
    raise_wake(home, "lunch?", env={"HEARTH_AGENT": "wren"})
    hearth(home, "wake", "--agent", "wren", "--note", "for wren alone")
    listed = hearth(home, "wake", "list", env={"HEARTH_AGENT": "ash"}).stdout
    assert re.search(r'<said by="wren" id="[^"]+">lunch\?</said>', listed) and "for wren alone" not in listed
    refused = hearth(home, "wake", "list", "--agent", "wren", env={"HEARTH_AGENT": "ash"}, check=False)
    assert refused.returncode == 1 and "only its own" in refused.stderr


def test_a_wake_that_cant_be_accepted_is_refused_with_the_reason(home, root):
    register(home, root)
    for args, says in ((["--agent", "nobody"], "nobody"), ([], "which agent"),
                       (["--agent", "ash", "--in", "soon"], "delay"), (["--agent", "ash", "--note", '"' * 1000], "4000")):
        refused = hearth(home, "wake", *args, check=False)
        assert refused.returncode == 1 and says in refused.stderr
    assert wakes(home) == {}


def test_status_says_what_each_wake_is_waiting_for_and_never_what_was_said(home, root, fake):
    register(home, root)
    raise_wake(home, "SECRET-NOTE")
    raise_wake(home, "SECRET-LATER", "--in", "1h")
    whys = [w["why"] for w in status(home)["wakes"]]
    assert "main conversation is not running" in whys[0] and whys[1].startswith("due 2")
    agent(home, "ash")
    done(home, "SECRET-NOTE")
    for shown in (hearth(home, "status").stdout, hearth(home, "status", "--json").stdout):
        assert "SECRET" not in shown
    assert status(home)["turns"][0]["outcome"] == "finished"
