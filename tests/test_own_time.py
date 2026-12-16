"""Time of an agent's own (docs/capabilities/GIVE-TIME.md)."""
import time

from conftest import SECRET_REPLY, agent, hearth, main_session, quiet, register, status, wait_until

OFTEN = ["[own_time]", 'every = "1s"', 'quiet = "0.5s"']


def own_turns(home) -> list:
    return [t for t in reversed(status(home)["turns"]) if t["begun_by"] == "own time"]


def test_a_quiet_agent_is_given_time_with_what_it_needs_gathered_for_it(home, root, fake):
    mark = '<said by="Ada" id="note-7">tea & toast?</said>'
    (root / "recent").write_text(mark.replace("&", "&amp;"))
    register(home, root, "ash", *OFTEN, f'show = ["cat {root}/recent", "echo this one fails; exit 3", "seq 9000"]')
    (home.agents / "ash" / "page.md").write_text("An unfinished idea: kites")
    agent(home, "ash")
    wait_until(lambda: len(fake.prompts()) >= 2, "time of its own, twice")
    first, second = (p["contexts"][0] for p in fake.prompts()[:2])
    for shown in first, second:
        assert len(shown) < 10_000 and "Nobody asked for anything" in shown and "An unfinished idea: kites" in shown
        assert mark.replace("&", "&amp;") in shown and "this one fails" in shown and "it exited 3" in shown
        head, *newest = shown[shown.index("`seq 9000` printed"):].split("\n")
        assert newest == [str(n) for n in range(9001 - len(newest), 9001)] and len(newest) > 100
        assert f"the first {9000 - len(newest)} are left out" in head
    assert SECRET_REPLY not in first and SECRET_REPLY in second


def test_a_conversation_in_use_is_not_given_time(home, root, fake):
    register(home, root, "ash", "[own_time]", 'every = "1s"', 'quiet = "1.5s"')
    agent(home, "ash")
    fake.set("hold")
    fake.type(main_session(home), "hello")
    wait_until(fake.prompts, "the typed turn")
    quiet(2)
    fake.unset("hold")
    ended = wait_until(lambda: fake.entries("turn-end"), "the typed turn to end")[0]["t"]
    wait_until(lambda: own_turns(home), "time of its own")
    assert own_turns(home)[0]["started_at"] - ended >= 1.4


def test_time_is_given_only_between_the_manifests_hours(home, root, fake):
    def hours(*offsets) -> list:
        return [f'between = {[time.strftime("%H:%M", time.localtime(time.time() + h * 3600)) for h in offsets]}']
    manifest = register(home, root, "ash", *OFTEN, *hours(2, 4)).manifest
    agent(home, "ash")
    quiet(2.5)
    assert own_turns(home) == []
    manifest.write_text(manifest.read_text().replace(*[h[0] for h in (hours(2, 4), hours(-2, 2))]))
    wait_until(lambda: own_turns(home), "time of its own")


def test_time_missed_while_the_agent_was_down_is_not_made_up(home, root, fake):
    register(home, root, "ash", "[own_time]", 'every = "2s"', 'quiet = "0.1s"')
    agent(home, "ash")
    wait_until(lambda: own_turns(home), "time of its own")
    wait_until(lambda: fake.entries("turn-end"), "its end")
    hearth(home, "agent", "remove", "ash")
    quiet(3)
    register(home, root, "ash", "[own_time]", 'every = "2s"', 'quiet = "0.1s"')
    back = time.time()
    agent(home, "ash")
    wait_until(lambda: len(own_turns(home)) == 2, "time of its own again")
    assert own_turns(home)[1]["started_at"] - back >= 2
