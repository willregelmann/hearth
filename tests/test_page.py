"""An agent's page (docs/primitives/PAGE.md)."""
from conftest import agent, hearth, main_session, register, status, wait_until

PAGE = "# Ash\n\nI care about <small> things & \"quiet\" ones.\n"


def add(home, root) -> None:
    (root / "seed.md").write_text(PAGE)
    hearth(home, "agent", "add", "ash", "--page", str(root / "seed.md"))


def opening(start: dict) -> str:
    assert all(len(c) < 10_000 for c in start["contexts"])
    return "\n".join(start["contexts"])


def test_every_session_starts_with_the_page_in_full_as_it_is_now_after_a_compaction_too(home, root, fake):
    add(home, root)
    agent(home, "ash")
    assert PAGE in opening(fake.starts[0])
    page = home.agents / "ash" / "page.md"
    page.write_text(PAGE + "\nAn idea: " + "x" * 5000)
    fake.type(main_session(home), "/compact")
    wait_until(lambda: len(fake.starts) == 2, "the compaction")
    assert page.read_text() in opening(fake.starts[1])


def test_hearth_never_writes_over_a_page(home, root, fake):
    add(home, root)
    page = home.agents / "ash" / "page.md"
    page.write_text("mine now")
    agent(home, "ash")
    hearth(home, "agent", "remove", "ash")
    add(home, root)
    assert page.read_text() == "mine now"


def test_a_page_too_long_to_show_whole_says_so_to_the_agent_and_on_status(home, root, fake):
    add(home, root)
    (home.agents / "ash" / "page.md").write_text("x" * 7000)
    agent(home, "ash")
    assert "only its first 6000 are shown" in opening(fake.starts[0])
    assert status(home)["page"]["unseen"] == 1000


def test_an_agent_may_edit_its_page_without_being_judged(home, root, fake):
    register(home, root)
    agent(home, "ash")
    page = (home.agents / "ash" / "page.md").resolve()
    assert fake.starts[0]["settings"]["permissions"]["allow"] == [f"Read(/{page})", f"Edit(/{page})"]
