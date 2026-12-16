"""The owner hears when an agent stops working, and when that is over (docs/capabilities/TELL.md)."""
import pytest

from conftest import configure, hearth, main_session, quiet, register, status, wait_until


@pytest.fixture
def owner(home, root, fake):
    """Registers an agent that tells its owner, and reads what the owner was told: (problem, state) pairs."""
    configure(home, fake, retry_max_s=0.4, sign_in_s=0.1)

    def told() -> list:
        return [tuple(line.split()[:2]) for line in (root / "told").read_text().splitlines()]

    def add(*lines: str):
        (root / "told").touch()
        command = f'[ ! -e {root}/deaf ] && read -r text && echo "$HEARTH_PROBLEM $HEARTH_PROBLEM_STATE $text" >> {root}/told'
        register(home, root, "ash", f"tell = '''{command}'''", *lines)
        return told
    return add


def stays(told, *expected) -> None:
    """The owner is told this, and nothing more."""
    wait_until(lambda: len(told()) >= len(expected), f"{expected} to be told")
    quiet()
    assert told() == list(expected)


def test_a_main_conversation_that_cant_be_brought_back_is_told_once_and_again_when_it_is_over(home, root, fake, keeper, owner):
    fake.set("untrusted")
    told = owner()
    keeper()
    stays(told, ("down", "began"))
    assert "Workspace not trusted" in (root / "told").read_text()
    fake.unset("untrusted")
    stays(told, ("down", "began"), ("down", "over"))


def test_a_restarted_keeper_does_not_tell_again(home, root, fake, keeper, owner):
    fake.set("untrusted")
    told = owner()
    end = keeper()
    stays(told, ("down", "began"))
    end()
    keeper()
    stays(told, ("down", "began"))


@pytest.mark.parametrize("signal, text", [("signed-out", ""), ("expires", "2020-01-01T00:00:00.000Z")])
def test_a_sign_in_that_has_ended_is_told(home, root, fake, keeper, owner, signal, text):
    told = owner()
    keeper()
    main_session(home)
    fake.set(signal, text)
    stays(told, ("signed-out", "began"))
    fake.unset(signal)
    stays(told, ("signed-out", "began"), ("signed-out", "over"))


def test_a_turn_refused_for_its_sign_in_is_told_until_one_finishes(home, root, fake, keeper, owner):
    told = owner()
    keeper()
    fake.set("fail", "authentication_failed")
    fake.type(main_session(home), "hello")
    stays(told, ("signed-out", "began"))
    fake.unset("fail")
    fake.type(main_session(home), "hello again")
    stays(told, ("signed-out", "began"), ("signed-out", "over"))


def test_turns_that_fail_one_after_another_are_told_with_the_reason_until_one_finishes(home, root, fake, keeper, owner):
    told = owner()
    keeper()
    fake.set("fail", "rate_limit")
    main_session(home)
    hearth(home, "wake", "--agent", "ash", "--note", "PRIVATE-NOTE")
    stays(told, ("failing", "began"))
    assert "API Error: rate_limit" in (root / "told").read_text()
    assert "PRIVATE-NOTE" not in (root / "told").read_text()
    fake.unset("fail")
    stays(told, ("failing", "began"), ("failing", "over"))


def test_the_daily_limit_is_told(home, root, fake, keeper, owner):
    told = owner("unasked_turns_a_day = 1")
    keeper()
    main_session(home)
    quiet()
    assert told() == []
    hearth(home, "wake", "--agent", "ash", "--note", "PRIVATE-NOTE")
    stays(told, ("limit", "began"))
    assert "PRIVATE-NOTE" not in (root / "told").read_text()


def test_an_agent_silent_for_too_long_is_told_and_over_when_it_finishes_a_turn(home, root, fake, keeper, owner):
    told = owner('silent_after = "2s"')
    keeper()
    main_session(home)
    stays(told, ("silent", "began"))
    fake.type(main_session(home), "hello")
    wait_until(lambda: ("silent", "over") in told(), "the silence to be over")


def test_a_command_that_fails_shows_on_status_and_the_news_is_told_when_it_works(home, root, fake, keeper, owner):
    (root / "deaf").touch()
    fake.set("untrusted")
    told = owner()
    keeper()
    wait_until(lambda: any(p["failure"] for p in status(home)["problems"]), "the failure to show")
    assert "NOT BE TOLD" in hearth(home, "status").stdout and told() == []
    (root / "deaf").unlink()
    stays(told, ("down", "began"))
    assert [p["failure"] for p in status(home)["problems"]] == [None]


def test_a_failure_that_the_next_try_puts_right_is_not_told(home, root, fake, keeper, owner):
    told = owner()
    configure(home, fake, retry_s=1.0)
    fake.set("untrusted")
    keeper()
    wait_until(lambda: status(home)["main"]["problem"], "the first try to fail")
    fake.unset("untrusted")
    main_session(home)
    quiet(1.5)
    assert told() == []
