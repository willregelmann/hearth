"""Keeping each agent's main conversation running (docs/capabilities/KEEP.md, docs/primitives/CONVERSATION.md)."""
import os
import signal
import subprocess
import sys

from conftest import agent, configure, hearth, main_session, quiet, register, status, wait_until, wakes


# Longer than a session's monitor takes to start: until it has, the session can't be reached.
QUIET_S = 4.0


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
    assert times[4] - times[3] >= 3.5       # 4 seconds after the third try, less what a slow machine adds to it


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
                              cwd=root / "elsewhere", env={**os.environ, "HEARTH_HOME": str(home.root), "AGENT_MAIN_SESSION": "the caller's"},
                              start_new_session=True)
    try:
        main, here = wait_until(lambda: fake.starts if len(fake.starts) == 2 else None, "both sessions")
        assert here["cwd"].endswith("elsewhere") and main["cwd"].endswith("ash-work")
        for same in ("agent", "config_dir", "foo"):
            assert here[same] == main[same]
        assert here["options"]["--model"] == "haiku" and here["options"]["--plugin-dir"] == main["options"]["--plugin-dir"]
        assert (main["main"], here["main"]) == (main["session"], None)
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


def test_a_cleared_main_session_is_told_its_new_id_once_nothing_is_going_on_in_it(home, root, fake, keeper):
    configure(home, fake, quiet_s=QUIET_S)
    register(home, root)
    keeper()
    session = main_session(home)
    fake.type(session, "/clear")
    cleared = wait_until(lambda: next((s for s in fake.starts if s["source"] == "clear"), None), "the clear")
    assert cleared["main"] == session
    fake.set("hold")
    fake.type(cleared["session"], "hello")
    quiet(QUIET_S + 1)
    assert len(fake.starts) == 2
    fake.unset("hold")
    again = wait_until(lambda: fake.starts[2:], "the session to be started again")[0]
    assert (again["session"], again["source"], again["main"]) == (cleared["session"], "resume", cleared["session"])


def test_a_session_that_nothing_can_reach_is_reported_and_started_again_but_not_during_a_turn(home, root, fake, keeper):
    configure(home, fake, quiet_s=QUIET_S)
    register(home, root)
    keeper()
    session = main_session(home)
    fake.set("hold")
    fake.type(session, "a long job")
    wait_until(lambda: fake.prompts(), "the turn to begin")
    fake.set("deaf")
    assert "monitor" in wait_until(lambda: status(home)["main"]["lacks"], "the loss to be reported")
    hearth(home, "wake", "--agent", "ash", "--note", "are you there?")
    fake.unset("deaf")
    quiet(QUIET_S + 1)
    assert len(fake.starts) == 1
    fake.unset("hold")
    wait_until(lambda: wakes(home)["are you there?"] == "done", "the wake to get through")
    assert main_session(home) == session and len(fake.starts) == 2


def test_a_session_can_still_be_reached_when_the_machine_runs_short_of_memory(home, root, fake, keeper):
    register(home, root)
    keeper()
    main_session(home)
    fake.set("short-of-memory")
    quiet()
    assert status(home)["main"]["lacks"] is None


def test_the_main_conversation_is_brought_back_after_its_working_directory_changes(home, root, fake, keeper):
    ash = register(home, root)
    keeper()
    session = main_session(home)
    typed_turn(fake, session)
    (root / "moved").mkdir()
    ash.manifest.write_text(ash.manifest.read_text().replace("ash-work", "moved"))
    for _ in range(2):
        hearth(home, "agent", "reload", "ash")
        assert main_session(home) == session
    assert fake.starts[-1]["cwd"].endswith("moved")


def test_a_session_is_the_same_one_in_whatever_time_zone_it_is_looked_at(home, root, fake, keeper):
    register(home, root, "ash", "[env]", 'TZ = "Asia/Tokyo"')
    keeper()
    main_session(home)
    quiet()
    assert status(home)["main"]["running"] and len(fake.starts) == 1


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


def test_a_new_main_conversation_is_new_however_fast_the_keeper_is(home, root, fake, keeper):
    configure(home, fake, tick_s=0.001)
    register(home, root)
    keeper()
    had = [main_session(home)]
    for _ in range(3):
        typed_turn(fake, had[-1])
        agent(home, "ash", "--new")
        had.append(main_session(home))
        assert status(home)["beside"] == []
    assert len(set(had)) == 4


def test_only_one_keeper_runs_for_a_home(home, keeper):
    keeper()
    wait_until(lambda: "another hearth keep" in hearth(home, "keep", check=False).stderr)
