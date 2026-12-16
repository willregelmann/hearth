"""Keeping each agent's main conversation running (docs/capabilities/KEEP.md, docs/primitives/CONVERSATION.md)."""
import os
import signal
import subprocess
import sys

from conftest import agent, configure, hearth, main_session, quiet, register, status, wait_until


def kill(fake, session: str) -> None:
    """As a crash or the out-of-memory killer does: nothing in the session gets to say anything."""
    os.kill([s for s in fake.starts if s["session"] == session][-1]["pid"], signal.SIGKILL)


def typed_turn(fake, session: str, text: str = "hello") -> None:
    fake.type(session, text)
    wait_until(lambda: any(t["session"] == session for t in fake.entries("turn-end")), "the typed turn to end")


def test_the_same_main_conversation_is_brought_back_after_it_dies(home, root, fake, keeper):
    register(home, root)
    keeper()
    session = main_session(home)
    typed_turn(fake, session)
    kill(fake, session)
    wait_until(lambda: len(fake.starts) == 2, "the session to come back")
    assert main_session(home) == session
    assert [(s["session"], s["source"]) for s in fake.starts] == [(session, "startup"), (session, "resume")]


def test_a_restart_of_the_keeper_leaves_the_main_conversation_running(home, root, fake, keeper):
    register(home, root)
    stop = keeper()
    session = main_session(home)
    stop()
    keeper()
    quiet()
    assert main_session(home) == session and len(fake.starts) == 1


def test_a_main_conversation_that_cant_be_brought_back_is_reported_and_no_empty_one_takes_its_place(
        home, root, fake, keeper):
    register(home, root)
    keeper()
    session = main_session(home)
    typed_turn(fake, session)
    fake.transcript(session).unlink()
    kill(fake, session)
    problem = wait_until(lambda: status(home)["main"]["problem"], "the problem to be reported")
    quiet()
    assert session in problem and "can't be brought back" in problem
    assert len(fake.starts) == 1
    agent(home, "ash", "--new")
    assert main_session(home) != session


def test_bringing_a_session_back_is_tried_less_and_less_often_while_it_keeps_dying(home, root, fake, keeper):
    configure(home, fake, settled_s=60.0, retry_s=1.0, retry_max_s=60.0)
    register(home, root)
    keeper()
    typed_turn(fake, main_session(home))
    for n in range(2, 5):
        kill(fake, fake.starts[0]["session"])
        wait_until(lambda: len(fake.starts) == n, f"start {n}")
    times = [s["t"] for s in fake.entries("starting")]
    assert times[3] - times[2] >= 3.5       # 4 seconds after the third try, less what a slow machine adds to it


def test_one_agent_that_wont_start_holds_up_no_other(home, root, fake, keeper):
    broken = register(home, root, "broken")
    broken.manifest.write_text("workdir = 3\n")
    register(home, root, "ash")
    keeper()
    main_session(home, "ash")
    assert "workdir" in wait_until(lambda: status(home, "broken")["problem"])


def test_trust_and_sign_in_are_asked_of_the_person(home, root, fake):
    ash = register(home, root)
    for obstacle in ("signed-out", "untrusted"):
        fake.set(obstacle)
        refused = agent(home, "ash", check=False)
        assert refused.returncode == 1
        assert f"cd {ash.workdir} && agent ash --here" in refused.stderr
        fake.unset(obstacle)
    assert fake.starts == []


def test_joining_starts_the_main_conversation_once_and_joins_the_same_one_again(home, root, fake):
    register(home, root)
    agent(home, "ash")
    agent(home, "ash")
    [start] = fake.starts
    assert [a["job"] for a in fake.entries("attach")] == [start["session"][:8]] * 2


def test_a_session_beside_the_main_one_runs_in_the_callers_folder_and_never_becomes_the_main_one(home, root, fake):
    register(home, root, "ash", 'model = "haiku"', "[env]", 'FOO = "bar"')
    agent(home, "ash")
    (root / "elsewhere").mkdir()
    beside = subprocess.Popen([sys.executable, "-c", "from hearth.cli import join; join()", "ash", "--here"],
                              cwd=root / "elsewhere", env={**os.environ, "HEARTH_HOME": str(home.root), "AGENT_MAIN_SESSION": "1"},
                              start_new_session=True)
    try:
        main, here = wait_until(lambda: fake.starts if len(fake.starts) == 2 else None, "both sessions")
        assert here["cwd"].endswith("elsewhere") and main["cwd"].endswith("ash-work")
        for same in ("agent", "config_dir", "foo"):
            assert here[same] == main[same]
        assert here["options"]["--model"] == "haiku" and here["options"]["--plugin-dir"] == main["options"]["--plugin-dir"]
        assert (main["main"], here["main"]) == ("1", None)
        report = status(home)
        assert report["main"]["session"] == main["session"]
        assert [b["session"] for b in report["beside"]] == [here["session"]]
    finally:
        beside.terminate()
        beside.wait()


def test_the_main_conversation_is_the_one_a_person_cleared_it_into(home, root, fake, keeper):
    register(home, root)
    keeper()
    session = main_session(home)
    fake.type(session, "/clear")
    cleared = wait_until(lambda: next((s for s in fake.starts if s["source"] == "clear"), None), "the clear")["session"]
    typed_turn(fake, cleared)
    kill(fake, cleared)
    wait_until(lambda: len(fake.starts) == 3, "the session to come back")
    assert fake.starts[-1]["session"] == cleared


def test_removing_an_agent_stops_its_main_conversation_and_registering_it_again_brings_it_back(
        home, root, fake, keeper):
    manifest = register(home, root).manifest
    text = manifest.read_text()
    keeper()
    session = main_session(home)
    typed_turn(fake, session)
    hearth(home, "agent", "remove", "ash")
    wait_until(lambda: fake.entries("end"), "the session to stop")
    quiet()
    assert len(fake.starts) == 1
    hearth(home, "agent", "add", "ash", "--manifest", "-", stdin=text)
    assert main_session(home) == session


def test_a_reload_brings_the_same_conversation_back_with_the_manifest_as_it_is_now(home, root, fake, keeper):
    ash = register(home, root)
    keeper()
    session = main_session(home)
    typed_turn(fake, session)
    ash.manifest.write_text('model = "haiku"\n' + ash.manifest.read_text())
    hearth(home, "agent", "reload", "ash")
    assert main_session(home) == session
    assert fake.starts[-1]["options"]["--model"] == "haiku"


def test_only_one_keeper_runs_for_a_home(home, keeper):
    keeper()
    wait_until(lambda: "another hearth keep" in hearth(home, "keep", check=False).stderr)
