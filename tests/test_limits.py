"""What an agent may do (docs/primitives/AGENT.md)."""
from conftest import agent, hearth, main_session, register, status, wait_until, wakes


def test_status_shows_how_many_turns_nobody_typed_today_without_those_that_failed(home, root, fake):
    register(home, root)
    agent(home, "ash")

    def finishes(turns: int) -> None:
        wait_until(lambda: len(fake.entries("turn-end")) == turns, f"turn {turns} to end")

    fake.set("fail")
    fake.send(main_session(home), "<task-notification>\n<summary>Background work ended</summary>\n</task-notification>")
    finishes(1)
    fake.unset("fail")
    fake.type(main_session(home), "hello")
    finishes(2)
    fake.send(main_session(home), "Carry on from where you left off.")   # only looks typed
    finishes(3)
    hearth(home, "wake", "--agent", "ash", "--note", "look")
    wait_until(lambda: wakes(home)["look"] == "done", "the wake")
    assert status(home)["unasked_turns_today"] == 2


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
