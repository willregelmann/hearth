"""An agent is its manifest, and every process run for it is that agent's and no other's
(docs/primitives/AGENT.md)."""
import json
import re

import pytest

from conftest import agent, hearth, main_session, quiet, register, status, wait_until
from hearth import agent as agents
from hearth.home import ConfigError, Home

SCRUB = "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"


def install(ash, *ids: str) -> None:
    """What ``claude plugin list`` will find in the agent's configuration directory."""
    ash.config_dir.mkdir(parents=True, exist_ok=True)
    (ash.config_dir / "fake_plugins.json").write_text(json.dumps([{"id": i, "enabled": True} for i in ids]))


def test_an_agents_processes_name_its_configuration_directory_whatever_the_caller_is_set_to(home, root, fake):
    ash = register(home, root)
    hearth(home, "agent", "add", "wren")
    for name, directory in (("ash", ash.config_dir), ("wren", home.agents / "wren" / "claude")):
        agent(home, name, env={"CLAUDE_CONFIG_DIR": str(root / "someone-else"), "CLAUDE_CODE_SESSION_ID": "theirs"})
        assert fake.starts[-1]["config_dir"] == fake.entries("attach")[-1]["config_dir"] == str(directory)


def test_an_agent_in_claude_codes_default_directory_runs_with_the_variable_unset(home, root, fake, monkeypatch):
    monkeypatch.setenv("HOME", str(root))
    hearth(home, "agent", "add", "ash", "--config-dir", "~/.claude")
    agent(home, "ash", env={"CLAUDE_CONFIG_DIR": str(root / "someone-else")})
    assert fake.starts[0]["config_dir"] is None and fake.entries("attach")[0]["config_dir"] is None


@pytest.mark.parametrize("where", ["manifest", "user settings", "project settings", "environment"])
def test_an_agent_whose_plugins_could_not_tell_whose_they_are_is_refused(home, root, fake, where):
    ash = register(home, root, "ash", *(["[env]", f'{SCRUB} = "true"'] if where == "manifest" else []))
    settings = {"user settings": ash.config_dir, "project settings": ash.workdir / ".claude"}.get(where)
    if settings:
        settings.mkdir(exist_ok=True)
        (settings / "settings.json").write_text(json.dumps({"env": {SCRUB: "1"}}))
    refused = agent(home, "ash", check=False, env={SCRUB: "1"} if where == "environment" else {})
    assert refused.returncode == 1 and SCRUB in refused.stderr and "CLAUDE_CONFIG_DIR" in refused.stderr
    assert fake.starts == []


def test_an_agent_runs_with_exactly_the_plugins_its_manifest_declares_plus_hearths_own(home, root, fake):
    mine = root / "mine"
    (mine / ".claude-plugin").mkdir(parents=True)
    (mine / ".claude-plugin" / "plugin.json").write_text('{"name": "mine"}')
    ash = register(home, root, "ash", "[[plugin]]", 'id = "good@market"', "[[plugin]]", f'dir = "{mine}"')
    install(ash, "good@market", "stray@market")
    agent(home, "ash")
    assert fake.starts[0]["settings"]["enabledPlugins"] == {"good@market": True, "stray@market": False}
    assert fake.starts[0]["options"]["--plugin-dir"] == [str(mine), hearth(home, "plugin-dir").stdout.strip()]


def test_a_declared_plugin_that_wont_load_is_reported(home, root, fake):
    register(home, root, "ash", "[[plugin]]", 'id = "absent@market"', "[[plugin]]", 'dir = "/nowhere"')
    assert [(p["loads"], bool(p["detail"])) for p in status(home)["plugins"]] == [(False, True)] * 2


def test_an_agent_whose_installed_plugins_cant_be_listed_is_not_run_with_unknown_ones(home, root, fake):
    ash = register(home, root)
    ash.config_dir.mkdir()
    (ash.config_dir / "fake_plugins.json").write_text("not json")
    assert "plugin list" in agent(home, "ash", check=False).stderr
    assert fake.starts == []


def test_registering_reloading_and_removing_one_agent_leaves_another_agents_turn_alone(home, root, fake, keeper):
    register(home, root)
    keeper()
    fake.set("hold")
    fake.type(main_session(home), "a long job")
    wait_until(fake.prompts, "the turn to start")
    register(home, root, "wren")
    main_session(home, "wren")
    hearth(home, "agent", "reload", "wren")
    assert len(fake.starts) == 3
    hearth(home, "agent", "remove", "wren")
    quiet()
    fake.unset("hold")
    wait_until(lambda: fake.entries("turn-end"), "the turn to finish")
    assert [s["source"] for s in fake.starts if s["agent"] == "ash"] == ["startup"]


def test_installing_an_agents_plugins_adds_its_marketplaces_and_reports_what_failed(home, root, fake):
    ash = register(home, root, "ash", "[[marketplace]]", 'source = "some/market"', "[[plugin]]", 'id = "good@market"',
                   "[[plugin]]", 'id = "bad@market"')
    fake.refuse_install("bad@market")
    done = hearth(home, "agent", "install", "ash", check=False)
    assert done.returncode == 1
    assert "installed good@market" in done.stdout and "bad@market: FAILED" in done.stdout
    [added] = [json.loads(line) for line in (fake.dir / "marketplaces.jsonl").read_text().splitlines()]
    assert added == {"source": "some/market", "config": str(ash.config_dir)}


def test_install_sets_the_options_the_manifest_gives_each_plugin_and_reports_any_it_could_not(home, root, fake):
    desk = root / "desk-plugin"
    (desk / ".claude-plugin").mkdir(parents=True)
    (desk / ".claude-plugin" / "plugin.json").write_text('{"name": "desk"}')
    ash = register(home, root, "ash", "[[plugin]]", f'dir = "{desk}"', 'options = {home = "/desk"}',
                   "[[plugin]]", 'id = "other@market"', 'options = {token_file = "/run/secret"}')
    fake.refuse_configure("other@market")
    done = hearth(home, "agent", "install", "ash", check=False)
    assert done.returncode == 1
    assert "desk-plugin: options set (home)" in done.stdout and "other@market: options FAILED" in done.stdout
    settings = json.loads((ash.config_dir / "settings.json").read_text())
    assert settings["pluginConfigs"]["desk@inline"]["options"] == {"home": "/desk"}


@pytest.mark.parametrize("manifest, says", [
    ("colour = 'blue'", "unknown setting colour"),
    ("model = 7", "model must be a string"),
    ("[env]\nA = 1", "env must be a table of strings"),
    ("[env]\nCLAUDE_CONFIG_DIR = '/x'", "config_dir"),
    ("[[plugin]]\nid = 'noat'", "name@marketplace"),
    ("[[plugin]]\nid = 'a@b'\ndir = '/x'", "exactly one of dir or id"),
    ("[[plugin]]\nid = 'a@b'\noptions = {n = 3}", "options"),
    ("permission_mode = 'yolo'", "permission_mode"),
    ("claude_args = ['--permission-mode', 'plan']", "permission_mode"),
])
def test_a_manifest_that_makes_no_sense_is_refused_and_registers_nothing(home, manifest, says):
    done = hearth(home, "agent", "add", "ash", "--manifest", "-", stdin=manifest, check=False)
    assert done.returncode == 1 and says in done.stderr
    assert agents.names(home) == []


def test_an_agent_name_that_could_escape_the_agents_directory_is_refused(home):
    done = hearth(home, "agent", "add", "../evil", check=False)
    assert done.returncode == 1 and "not a usable agent name" in done.stderr


def test_with_no_hearth_home_and_no_home_directory_the_command_says_so(monkeypatch):
    def no_home():
        raise RuntimeError("Could not determine home directory.")
    monkeypatch.setattr("pathlib.Path.home", staticmethod(no_home))
    with pytest.raises(ConfigError, match="HEARTH_HOME"):
        Home.from_env({})


def test_an_agent_never_waits_for_a_person_to_allow_something(home, root, fake):
    register(home, root)
    register(home, root, "wren", 'permission_mode = "dontAsk"')
    agent(home, "ash")
    agent(home, "wren")
    assert [s["options"]["--permission-mode"] for s in fake.starts] == ["auto", "dontAsk"]
    assert all(s["settings"]["permissions"]["denyInsteadOfPrompting"] is True for s in fake.starts)


def test_auto_mode_is_told_that_the_wake_command_is_how_an_agent_waits(home, root, fake):
    register(home, root)
    agent(home, "ash")
    [told] = re.findall(r"^  (.* wake) --in ", "\n".join(fake.starts[0]["contexts"]), re.M)
    rules = fake.starts[0]["settings"]["autoMode"]["allow"]
    assert rules[0] == "$defaults" and f"`{told}`" in rules[1]
