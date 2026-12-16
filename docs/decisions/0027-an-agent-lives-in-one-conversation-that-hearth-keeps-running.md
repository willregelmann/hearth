# An agent lives in one conversation that Hearth keeps running, and wakes reach it through Hearth's plugin

Supersedes [ADR-0018](0018-hearth-learns-which-sessions-are-open-from-its-own-plugin-hooks.md), [ADR-0020](0020-a-turns-session-is-mapped-when-it-starts-and-hearths-session-hooks-live-in-each-agents-configuration-directory.md) and [ADR-0022](0022-on-kubernetes-an-agent-is-a-namespace-with-one-gateway-and-the-deployment-names-no-plugin.md), each in whole. Supersedes in part, with the rest of each still in force:

* [ADR-0014](0014-hearth-is-a-gateway-and-a-claude-code-plugin.md): that Hearth is a gateway turning wakes into turns, and the intent that went with it. This record brings back nothing it took out of Hearth.
* [ADR-0015](0015-hearth-names-neither-tapestry-nor-front-desk.md): that a source pushes to the gateway or is polled through a check. Hearth still names no source and no plugin.
* [ADR-0017](0017-a-wake-is-persisted-before-it-is-acknowledged-and-reaches-the-queue-by-push-or-poll.md): the polling half. A wake is still persisted before it is acknowledged and identified by its agent, source and key.
* [ADR-0024](0024-telemetry-is-opentelemetry-configured-only-by-otel-variables-with-the-sdk-optional.md): the wake's own span, the check's measurements, and each turn's context passed to Claude Code.
* [ADR-0026](0026-on-a-host-each-agent-can-run-as-its-own-linux-user-under-systemd.md): that the unit runs a gateway.

## Context and Problem Statement

Hearth ran each wake as a separate, non-interactive Claude Code run that resumed one of an agent's many conversations. An agent built that way has no single place where it is: nobody can walk up to it, it can't work in the background between wakes, and each of its conversations knows nothing of the others. The owner wants agents that each live in one continuous conversation, work in the background, act when nobody asked, and can be joined at any moment.

Since the gateway was built, Claude Code has gained background sessions that a person can join and leave, plugin monitors whose output starts a turn in an idle session, and hooks that fire for those turns. What did it still leave for Hearth to do, and how should Hearth do it?

## Decision Drivers

Measured with Claude Code 2.1.348 on macOS:

* A background session that is killed is not brought back, even with a wake-up of its own pending, and nothing starts one after a reboot.
* A one-off wake-up whose time passed while the session was down is dropped without a word.
* `claude respawn` runs the session's first prompt again when its transcript is gone, which is an empty conversation in the place of the old one. Resuming a conversation whose job is still listed starts a copy beside it.
* A monitor's line that arrives during a turn joins that turn, under the same prompt id. Text a prompt hook adds reaches the model in both cases. A prompt hook can refuse a monitor's prompt, and then no turn runs.
* Monitors don't start in non-interactive runs.
* A monitor can end while its session goes on: the agent can stop its background tasks, the process can die, and Claude Code ends background shells in an idle session under memory pressure.
* Claude Code chooses the id of a new background session and ignores one it is given. `claude respawn` of a session that has had no turn keeps its id and reads its settings file again.
* A program run in a session inherits the session's environment, another Claude Code session included. A running session doesn't read its environment again, so after a person clears it, it has a new id and the old environment.
* A conversation can be resumed from another folder than the one it began in. Its transcript stays where it was, though the session start hook names a path in the new folder.

## Considered Options

* Keep the gateway, and give each agent one conversation in it
* Keep a background session running per agent, and deliver wakes through a monitor and hooks in Hearth's plugin
* Keep a background session running per agent, and start a separate run for each wake

## Decision Outcome

Chosen option: the second. The owner asked for the one conversation and for delivery through a monitor (2026-12-15). The rest was decided by Claude, building it.

* **The main conversation is a background session of Claude Code's own.** Hearth doesn't hold it as a child process, so restarting Hearth doesn't touch it.
* **`hearth keep` brings it back by resuming it, never by `respawn`**, after removing the old job. Before that it checks that there is something to resume. A conversation that has had a turn and has lost its transcript is reported, and only the owner can begin a new one.
* **The main session is told its own id**, in `AGENT_MAIN_SESSION`. A flag would be inherited by any session opened from inside it. A new main session is therefore started twice: once to learn its id, and again, before any turn, to be told it. That is the one use of `respawn`.
* **Being there means being reachable.** The monitor records its process with the session. When it is gone, the session is replaced by resuming the same conversation in a new one. So is a session that was cleared, to tell it its new id. Both wait until nothing has happened in the session for a while, because a restart drops whoever has it open and Claude Code doesn't say whether anyone has.
* **A signal is also the test of a turn that has gone on for long.** It joins a turn that is under way and is a prompt of its own when the turn is over, so a turn whose end was never recorded is found out even when no hook ran.
* **The monitor only signals, and the prompt hook shows.** The hook takes the wakes and adds them to the turn in one step, so what is recorded as shown is what was shown. The signal itself carries nothing, because Claude Code escapes what a monitor prints and a signal can arrive after the wake was already shown.
* **A wake is done when the turn's Stop hook fires.** Any other end, including the session's death, leaves it owed.
* **There is no socket and no server.** Hooks, monitors, the keeper and the command all work on one database, which is what makes a wake acceptable while nothing is running. A source raises a wake by running `hearth wake`.
* **Checks and polling leave.** A source that has to be polled can be polled by its own plugin's monitor, inside the session, which Claude Code now provides.
* **Several named conversations per agent leave.** A wake is for the conversation that set it or for the main one.
* **The Kubernetes deployment leaves.** It ran the gateway in a container with no background service and no sign-in of its own, and nothing has shown that the new shape works there.

The first option would have kept the separate runs, which can't be joined and can't have monitors. The third puts two writers on one conversation, which ADR-0018 existed to prevent.

### Consequences

* Good, because a person, a wake and the agent's own background work all meet in one conversation.
* Good, because the open-session records, the deferral of wakes, and the mapping of names to sessions are no longer needed.
* Bad, because a person who has the main conversation open and leaves it quiet can be dropped from it when it is replaced. They join it again with the same command.
* Bad, because Hearth now depends on more of Claude Code: background sessions, monitors, and which hooks fire when. They are listed in [Claude Code](../interfaces/CLAUDE-CODE.md).
* Bad, because one conversation grows without end and is compacted by Claude Code. What must survive a compaction has to be shown again at its start.

### Confirmation

[Keep](../capabilities/KEEP.md), [Deliver](../capabilities/DELIVER.md), [Conversation](../primitives/CONVERSATION.md) and [Wake](../primitives/WAKE.md) hold the rules, and each is tested against a stand-in for Claude Code that behaves as measured above.
