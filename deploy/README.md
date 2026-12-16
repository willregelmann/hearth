# Keeping agents running on a machine

`hearth keep` has to run whenever the machine does. It is an ordinary foreground process, and these files run it as a service. Stopping or restarting the service leaves the agents' conversations running. To stop an agent, run `hearth agent remove`.

Signing in and trusting a folder are yours to do, once for each agent: run `agent NAME --here` in the agent's working directory, accept the trust prompt, and use `/login`. Until then `hearth status` says what is missing.

## macOS

```
cp deploy/launchd/hearth.keep.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/hearth.keep.plist
```

It starts when you log in, finds `hearth` and `claude` in `~/.local/bin` or on your login shell's path, and logs to `~/Library/Logs/hearth.log`. To stop it: `launchctl bootout gui/$(id -u)/hearth.keep`.

## Linux, with each agent as its own user

One agent is one Linux user, whose home holds all of the agent's state, kept by a `hearth@<user>` systemd unit. As root, once:

```
python3 -m venv /opt/hearth && /opt/hearth/bin/pip install 'hearth[otel] @ git+https://github.com/willregelmann/hearth'
install -m 644 deploy/systemd/hearth@.service /etc/systemd/system/

useradd --create-home --shell /bin/bash wren && chmod 700 /home/wren
sudo -iu wren sh -c 'curl -fsSL https://claude.ai/install.sh | bash'
sudo -iu wren /opt/hearth/bin/hearth agent add wren --manifest - < wren.toml
sudo -iu wren /opt/hearth/bin/hearth agent install wren
sudo -iu wren sh -c 'cd ~/.hearth/agents/wren/work && /opt/hearth/bin/agent wren --here'

systemctl enable --now hearth@wren
```

Everything about the agent is then run as its user: `sudo -iu wren /opt/hearth/bin/agent wren` joins it, and `journalctl -u hearth@wren` shows the keeper's log. `~/.config/hearth/env` holds what the keeper's own environment needs, such as the `OTEL_*` variables. What the agent's sessions need goes in its manifest, because a background session doesn't inherit the keeper's environment.

Between agents the boundary is the OS: one can't read another's home, transcripts or credentials. It is soft while the agents' users can use sudo. To make it hard, give them none.

`deploy/systemd/test/run.sh` checks this with a real systemd and real users, in a container.
