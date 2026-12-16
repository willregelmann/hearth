"""What an agent may do, and how often without being asked (docs/primitives/AGENT.md)."""
from conftest import agent, hearth, main_session, quiet, register, status, wait_until, wakes


def raise_wake(home, note: str) -> None:
    hearth(home, "wake", "--agent", "ash", "--note", note)


def test_past_the_daily_limit_only_a_person_begins_a_turn_and_wakes_stay_owed(home, root, fake):
    manifest = register(home, root, "ash", "unasked_turns_a_day = 1", "[own_time]", 'every = "1s"', 'quiet = "1s"').manifest
    raise_wake(home, "within the limit")
    agent(home, "ash")
    wait_until(lambda: wakes(home)["within the limit"] == "done", "the first wake")
    raise_wake(home, "past it")
    fake.send(main_session(home), "<task-notification>\n<summary>Background work ended</summary>\n</task-notification>")
    quiet(2.5)
    fake.type(main_session(home), "hello")
    wait_until(lambda: len(fake.entries("turn-end")) == 2, "the typed turn")
    assert [p["prompt"] for p in fake.prompts()][1:] == ["hello"]
    assert wakes(home)["past it"] == "pending" and "today" in status(home)["wakes"][0]["why"]
    manifest.write_text(manifest.read_text().replace("a_day = 1", "a_day = 2"))
    wait_until(lambda: wakes(home)["past it"] == "done", "the owed wake")


def test_a_turn_that_only_looks_typed_is_one_of_those_it_gets_in_a_day(home, root, fake):
    register(home, root, "ash", "unasked_turns_a_day = 1")
    agent(home, "ash")
    fake.send(main_session(home), "Carry on from where you left off.")
    wait_until(lambda: fake.entries("turn-end"), "the turn to end")
    raise_wake(home, "past it")
    quiet()
    assert wakes(home)["past it"] == "pending" and "today" in status(home)["wakes"][0]["why"]


def test_a_turn_that_failed_is_not_one_of_those_it_gets_in_a_day(home, root, fake):
    register(home, root, "ash", "unasked_turns_a_day = 1")
    agent(home, "ash")
    fake.set("fail")
    raise_wake(home, "answer me")
    wait_until(lambda: len(fake.entries("turn-end")) == 2, "two failed turns")
    fake.unset("fail")
    wait_until(lambda: wakes(home)["answer me"] == "done", "a turn that finishes")


def test_what_arrives_past_the_limit_still_joins_a_turn_a_person_began(home, root, fake):
    register(home, root, "ash", "unasked_turns_a_day = 0")
    agent(home, "ash")
    fake.set("hold")
    fake.type(main_session(home), "hello")
    wait_until(fake.prompts, "the typed turn")
    fake.send(main_session(home), "<cross-session-message from=\"wren\">hi</cross-session-message>")
    wait_until(lambda: len(fake.prompts()) == 2, "the message to join it")
    fake.unset("hold")


def test_an_agent_is_told_what_it_may_do_and_claude_code_holds_it_to_what_needs_a_yes(home, root, fake):
    register(home, root)
    register(home, root, "wren", 'may = ["Feeding the cat"]', 'needs_a_yes = ["Opening the window"]')
    agent(home, "ash")
    agent(home, "wren")
    for start, may, needs in zip(fake.starts, ("Reading the web", "Feeding the cat"), ("Spending money", "Opening the window")):
        [told] = [c for c in start["contexts"] if c.startswith("What you may do")]
        before, after = told.split("What needs your owner's yes")
        assert may in before and needs in after
        rules = start["settings"]["autoMode"]
        assert rules["soft_deny"][0] == "$defaults" and needs in rules["soft_deny"]
        assert may not in str(rules["allow"])
