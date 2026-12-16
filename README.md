# Hearth

Hearth keeps [Claude Code](https://claude.com/claude-code) agents running, each in one continuous conversation that you can join at any moment.

Claude Code can run a session in the background, let you join and leave it, and start a turn in it when something happens. Hearth adds what that leaves out. When the session crashes or the machine restarts, Hearth brings it back as the same conversation. What the agent was to be told at some time, or by some other program, is written down first, so that it is shown late rather than lost. If the conversation can't be brought back, Hearth says so and doesn't start an empty one in its place.

Hearth is small on purpose: whatever else an agent needs, such as a memory or a way to talk to people, it gets from the Claude Code plugins its manifest declares.

The map of what Hearth is, and what must always hold, is in [docs/](docs/INTENT.md).

## Install

Hearth needs Python 3.11 or newer and Claude Code, on macOS or Linux, and has no Python dependencies.

```
pip install .
```

This puts two commands on your path: `agent`, for being with an agent, and `hearth`, for managing them. Everything Hearth keeps is under `~/.hearth`, or under the directory `HEARTH_HOME` names. It finds `claude` on your path; to point it elsewhere, set `HEARTH_CLAUDE`, or put `claude = "/path/to/claude"` in `config.toml` in Hearth's home.

## Start an agent

```
hearth agent add ash --workdir ~/work/ash --model sonnet
cd ~/work/ash && agent ash --here      # once: accept the trust prompt, and sign in with /login
hearth keep                            # leave this running; see deploy/ for running it as a service
agent ash                              # join it
```

An agent has a configuration directory of its own, so it has to be signed in once, and Claude Code runs nothing in the background in a folder you haven't trusted. Both are yours to give, and Hearth never gives them for you.

- `agent ash` joins the agent's main conversation, starting it if it isn't running. Leaving doesn't stop it.
- `agent ash --here` opens another session as the agent in the folder you are in, beside the main one.
- `agent ash --new` begins a new main conversation.
- `hearth keep` keeps every registered agent's main conversation running, and tries less and less often when one won't start. It also starts a session again that nothing due can reach any more, or that you cleared, once nothing has happened in it for a while; if you had it open, join it again. The conversations don't depend on it: they go on while it is stopped. [deploy/](deploy/README.md) has files for running it under launchd and systemd.

### Setting up an agent with plugins, step by step

On your own machine. For Linux with each agent as its own user, [deploy/](deploy/README.md) has the commands for steps 1, 3, 4 and 7.

1. **Install Hearth** and check that the service will find both programs. On macOS it looks in `~/.local/bin` and on a login shell's path, which leaves out what `.zshrc` adds:

   ```
   uv tool install git+https://github.com/willregelmann/hearth
   env -i HOME="$HOME" zsh -lc 'PATH="$HOME/.local/bin:$PATH"; command -v hearth claude'
   ```

2. **Write the manifest**, `ash.toml`, with the agent's plugins and what each is configured with, such as a server's address:

   ```toml
   model = "sonnet"

   [[marketplace]]
   source = "OWNER/REPO"

   [[plugin]]
   id = "NAME@MARKETPLACE"
   options = {server = "https://memory.example.com"}

   [own_time]
   every = "4h"
   between = ["09:00", "22:00"]
   ```

3. **Register it and install its plugins.** `--page` is optional.

   ```
   hearth agent add ash --manifest ash.toml --page page.md
   hearth agent install ash
   ```

4. **Trust its folder and sign it in.** This opens a session as the agent. Accept the trust prompt, then use `/login`. Without a `workdir` in the manifest, the folder is this one:

   ```
   cd ~/.hearth/agents/ash/work && agent ash --here
   ```

5. **Connect each plugin that has a server**, as its own documentation says. One that says it works on the configuration directory means the agent's, `~/.hearth/agents/ash/claude`, not `~/.claude`. Run its commands with `CLAUDE_CONFIG_DIR` set to that directory. Some finish setting up only after their first session, so leave this session and open another once they are connected.

6. **Start it** with `agent ash`, and leave again. It keeps running.

7. **Keep it running** with the service in [deploy/](deploy/README.md).

8. **Check it.**
   - `hearth status` says that `hearth keep` is running, the main conversation is running and each plugin loads.
   - `hearth wake --agent ash --note "say hello"` gives a finished turn on `hearth status` within a minute, and the reply when you join.
   - Kill the session's process, or restart the machine. `hearth status` shows the same conversation running again.

### The manifest

An agent is a name and a manifest, a TOML file at `agents/ash/agent.toml` in Hearth's home. `hearth agent add` writes it, from options or from a file (`--manifest file.toml`, or `-` for standard input). After editing it, run `hearth agent reload ash`, which brings the main conversation back with the manifest as it is now.

```toml
workdir = "~/work/ash"          # where the main conversation works; default: a directory of its own in Hearth's home
config_dir = "~/.claude"        # Claude Code's configuration directory; default: one of its own in Hearth's home
model = "sonnet"                # optional
permission_mode = "auto"        # any mode Claude Code accepts; this is the default
unasked_turns_a_day = 100       # how many turns a day can begin without a person typing; this is the default
may = ["..."]                   # what the agent is told it may do without asking; replaces the default list
needs_a_yes = ["..."]           # what needs your yes first; replaces the default list
tell = "notify-me"              # run when the agent stops working, and when that is over
silent_after = "2d"             # finishing no turn for this long is a problem; default: never
claude_args = []                # extra arguments for every session

[own_time]                      # time of its own; without this table it gets none
every = "4h"                    # at most this often
quiet = "15m"                   # only once the main conversation has been quiet this long; this is the default
between = ["09:00", "22:00"]    # in the machine's local time; default: all day
show = ["recent-messages"]      # commands whose output it is shown

[env]                           # extra environment for its sessions
SOME_TOKEN = "..."

[[marketplace]]                 # added before plugins are installed
source = "some-owner/some-marketplace"

[[plugin]]                      # a plugin installed into the agent's configuration directory
id = "name@marketplace"

[[plugin]]                      # a plugin loaded from a directory
dir = "~/plugins/mine"
options = {name = "value"}      # what the plugin asks to be configured with
```

An agent's plugins are exactly the ones its manifest declares, plus Hearth's own. `hearth agent install ash` adds the marketplaces, installs the plugins and sets their options. One that is missing or can't load is shown by `hearth status`.

`config_dir` is the directory Claude Code uses. For every directory but Claude Code's default, Hearth sets `CLAUDE_CONFIG_DIR` in every process it starts for the agent; for the default it leaves that unset, because setting it makes Claude Code look for its sign-in elsewhere. An agent is refused when `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` is on for it: that hides `CLAUDE_CONFIG_DIR` from its plugins, which would then act as you.

A main conversation never waits for you to allow something: what would have been asked is refused. Auto mode needs a model that supports it. In the settings Hearth writes for its agents, auto mode is told that running `hearth wake` is how an agent waits; without that it refuses the command. In any other mode that would ask first, give the agent a rule of your own for it.

All of a home's agents run as you. They are told apart by configuration and not by a boundary of the operating system: one can read another's files and credentials. If you need that boundary, give each its own user, as [deploy/](deploy/README.md) describes.

### The page

Each agent has a page, `agents/ash/page.md` in Hearth's home: its name, what it cares about, what it is curious about and its unfinished ideas, in its own words. Every session of the agent starts with it in full, and so does the conversation after a compaction. Hearth writes it once, when you register the agent, from `hearth agent add ash --page FILE` or from a few empty headings. After that only the agent and you write it. Only its first 4000 characters are shown, and a longer one is reported to the agent and on `hearth status`.

## Wakes

A wake is how something gets an agent's attention, now or later:

```
hearth wake --agent ash --source ci --key run-4411 --note "the build went red"
hearth wake --agent ash --in 30m --note "look at the build again"
hearth wake list                # not yet done; --all for the rest; an agent sees only its own
hearth wake cancel 12 --reason 'the deploy was rolled back'
```

It carries a source label, a key and a note, and no payload: the source's own tools show the agent what it is about. It is accepted whether or not anything is running, and it is written down before the command says so. A key already accepted from that source for that agent raises nothing again, so a source can retry safely.

When a wake is due, it starts a turn in the conversation it is for, or joins the turn under way there. A wake an agent sets is for the conversation that set it, or for the main one if that is no longer running. It is done only when a turn that was shown it has finished. If the turn fails or the session dies, the wake is shown again later, and says that it may have been seen before. After a failed turn the agent is given no other until a while has passed, longer with each failure in a row.

## What an agent may do

Every session starts by telling the agent what it may do without asking and what needs your yes. By default it may do anything in its own working directory and repositories, read the web, and message you and other agents. Spending money, contacting anyone else, and changing your systems or its own access need a yes. `may` and `needs_a_yes` in the manifest replace those lists. A yes is something you type in the conversation.

In auto mode, the `needs_a_yes` list is also given to the model that judges each action, as `autoMode.soft_deny`, beside Claude Code's own rules. This is a judgment and not a boundary: it reads what a command does, and can be wrong both ways. The `may` list is not given to it, so an agent will sometimes be refused something on that list. To loosen that, add a sentence to `autoMode.allow` after `"$defaults"`, in `settings.json` in the agent's configuration directory. An entry there overrides Claude Code's own soft blocks, so keep it narrow.

At most `unasked_turns_a_day` turns a day begin without a person typing, whether from wakes, time of its own, background work or other sessions. One that failed, as each does at your plan's limit, isn't counted. Past that, wakes wait for the next day and what you type still works. A message Claude Code itself delivers from another session, or its notice that background work ended, is refused past the limit and not kept. Claude Code's own scheduling tools are switched off, because what they start can't be told from what you type when it arrives.

## Time of its own

An agent whose manifest has an `[own_time]` table gets a turn in which nobody asked for anything, when its main conversation has been quiet. It is shown its page, what it said at the end of its last such turn, and what each command under `show` prints. It is told to choose one thing and spend the time on that, to keep the results in a file in its working directory with a line or two about them on its page, and that it can also leave it. The interval is counted from the last such turn, whatever was restarted since. However many it missed while the machine was off, it gets one when it is back.

The commands run with `sh`, in the agent's working directory and with its environment, each for at most 15 seconds. Their output is shown unchanged. They share a few thousand characters, and of a longer output only the last whole lines are shown, with how many were left out, so have a command print the newest last.

## The plugin

Hearth's plugin ships inside the package and is loaded into every session Hearth starts. It tells the agent who it is, how to wait and which wakes it has pending, it records how turns end, and its monitor signals the session when something is due. `/hearth:wake`, `/hearth:status` and `/hearth:agents` run the `hearth` command.

Any plugin can tell an agent's main conversation from its others: a session is the main one when `AGENT_MAIN_SESSION` in its environment is its own session id. A session opened from inside the main one can inherit the variable, and then it names the other.

What Hearth passes on from someone is marked as theirs: `<said by="NAME" id="ID">words</said>`, or `<said self id="ID">words</said>` for what the agent wrote itself.

## Status

`hearth status` shows, for each agent, whether its main conversation is running and can be reached and if not why, the sessions beside it, its plugins, the wakes it is owed and what each is waiting for, and its recent turns. `--json` is for scripts. What was said is never shown.

## Hearing that an agent has stopped

While `hearth keep` runs, it runs the manifest's `tell` command when one of these begins, and again when it is over:

| `HEARTH_PROBLEM` | What it means |
|---|---|
| `down` | The main conversation can't be kept running |
| `signed-out` | The agent has to be signed in again |
| `failing` | Several turns in a row have failed, as they do at your plan's limit |
| `limit` | The agent has had its day's turns that nobody typed |
| `silent` | No turn has finished for as long as `silent_after` |

The news is on the command's standard input. `HEARTH_PROBLEM_STATE` is `began` or `over`, and `HEARTH_AGENT` names the agent. The command runs with `sh` in the agent's directory in Hearth's home, for at most 30 seconds. One that fails is tried again later and shows on `hearth status`. Nothing is told while `hearth keep` itself isn't running.

## Telemetry

Install `hearth[otel]` and set the standard OpenTelemetry variables for `hearth keep`; with none set, Hearth exports nothing.

```
OTEL_EXPORTER_OTLP_ENDPOINT=http://collector:4318   # OTLP over HTTP/protobuf
```

It exports a `hearth.turn` span for each turn, linked to the trace each wake was raised in (`hearth wake` records any `TRACEPARENT` it runs under), and measurements of whether each main conversation is running and can be reached, how its starts and turns went, and how late wakes were shown. No prompt, reply or note is ever exported. To join these with Claude Code's own telemetry, use `session.id` and `prompt.id`; an agent whose manifest turns that on also carries `hearth.agent`.

## Development

```
uv run --extra dev pytest
```

The tests fake only the `claude` program (`tests/fake_claude.py`). The keeper, the store, the hooks, the monitor and the commands are the real ones.
