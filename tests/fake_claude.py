"""A stand-in for the claude program, at the boundary Hearth meets it.

It does what Claude Code does that Hearth depends on, as observed with the real program: background
sessions that outlive the command that started them and inherit nothing from it, the hooks and monitors of
the plugin directories a session is given, prompts that start a turn or join the one under way, and the
``agents``, ``attach``, ``stop``, ``rm``, ``respawn``, ``auth`` and ``plugin`` subcommands.

What it does is steered from the directory named by FAKE_CLAUDE_DIR:
  hold           while this file exists, a turn goes on
  fail           while this file exists, turns end in an API error, the one it names if any
  go-on          while this file exists, a turn that stopped goes on, as another plugin's hook can make it
  say-nothing    while this file exists, the hooks that say a turn ended don't run
  deaf           while this file exists, background work, monitors included, is ended
  short-of-memory  while this file exists, so is that of every session not told to leave it alone
  signed-out     while this file exists, nobody is signed in
  expires        when the sign-in runs out
  untrusted      while this file exists, background sessions are refused
  stillborn      while this file exists, a background session dies before it starts
  sent/<id>      a prompt that session gets from something other than a person, with nothing to show it
  typed/<id>     a prompt a person types in that session; /clear and /compact do what they do
  jobs/          the background sessions it lists
  log.jsonl      what happened, one event a line

A conversation that has had a turn has a transcript in the configuration directory, in a folder named after
the working directory it began in.
"""
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

CTRL = Path(os.environ["FAKE_CLAUDE_DIR"])
VALUE_OPTIONS = {"--model", "--resume", "--settings", "--plugin-dir", "--permission-mode", "--name"}
INHERITED = ("PATH", "HOME", "FAKE_CLAUDE_DIR", "CLAUDE_CONFIG_DIR")


def log(event: str, **entry) -> None:
    # Unbuffered: a line written in pieces could have another process's line in the middle.
    with open(CTRL / "log.jsonl", "ab", buffering=0) as f:
        f.write((json.dumps({"event": event, "t": time.time(), **entry}) + "\n").encode())


def there(name: str) -> bool:
    return (CTRL / name).exists()


def plugin_command(args: list) -> int:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", str(CTRL / "config")))
    store = config / "fake_plugins.json"
    if args[:1] == ["list"]:
        print(store.read_text() if store.exists() else "[]")
        return 0
    if args[:2] == ["marketplace", "add"]:
        with open(CTRL / "marketplaces.jsonl", "a") as f:
            f.write(json.dumps({"source": args[2], "config": str(config)}) + "\n")
        print(json.dumps({"command": "marketplace-add", "outcome": "ok", "message": f"added {args[2]}"}))
        return 0
    if args[:1] == ["configure"] and "--values-stdin" in args:
        refused = (CTRL / "unconfigurable").read_text().split() if (CTRL / "unconfigurable").exists() else []
        if args[1] in refused:
            print(f"No installed plugin has the id \"{args[1]}\".", file=sys.stderr)
            return 1
        config.mkdir(parents=True, exist_ok=True)
        path = config / "settings.json"
        settings = json.loads(path.read_text()) if path.exists() else {}
        settings.setdefault("pluginConfigs", {}).setdefault(args[1], {}).setdefault("options", {}).update(
            json.loads(sys.stdin.read()))
        path.write_text(json.dumps(settings))
        print("Configuration saved. Restart Claude Code to apply it.")
        return 0
    if args[:1] == ["install"]:
        refused = (CTRL / "unknown-plugins").read_text().split() if (CTRL / "unknown-plugins").exists() else []
        if args[1] in refused:
            print(json.dumps({"command": "install", "outcome": "failed", "message": f"{args[1]} is not in any marketplace"}))
            return 1
        config.mkdir(parents=True, exist_ok=True)
        have = json.loads(store.read_text()) if store.exists() else []
        have.append({"id": args[1], "enabled": True})
        store.write_text(json.dumps(have))
        print(json.dumps({"command": "install", "outcome": "ok", "message": f"installed {args[1]}"}))
        return 0
    return 2


class Session:
    """One running session: its hooks, its monitors and its turns."""

    def __init__(self, options: dict, job: str = None):
        self.job, self.options = job, options
        self.id = options.get("--resume") or str(uuid.uuid4())
        if job:
            self.id = job_of(job)["sessionId"]
        self.settings = json.loads(Path(options["--settings"]).read_text()) if "--settings" in options else {}
        self.env = {**os.environ, **self.settings.get("env", {}), "CLAUDE_PID": str(os.getpid())}
        self.events: queue.Queue = queue.Queue()
        self.stopping = False
        self.began_in = next((p.parent for p in transcripts(self.id)), None)
        self.monitors_running: list = []

    def hooks(self, event: str, **data) -> list:
        answers = []
        for directory in self.options["--plugin-dir"]:
            path = Path(directory) / "hooks" / "hooks.json"
            hooks = json.loads(path.read_text())["hooks"] if path.exists() else {}
            for hook in (h for group in hooks.get(event, []) for h in group["hooks"]):
                payload = {"session_id": self.id, "transcript_path": str(self.transcript), "hook_event_name": event, **data}
                done = subprocess.run(hook["command"], shell=True, input=json.dumps(payload), capture_output=True,
                                      text=True, env={**self.env, "CLAUDE_CODE_SESSION_ID": self.id})
                if done.stderr:
                    log("hook-error", hook=event, stderr=done.stderr)
                if done.stdout.strip():
                    answers.append(json.loads(done.stdout))
        return answers

    @property
    def transcript(self) -> Path:
        return (self.began_in or folder()) / f"{self.id}.jsonl"

    def start(self, source: str) -> None:
        # Where it would begin now, whatever folder it began in: that is what Claude Code says at this point.
        began_in, self.began_in = self.began_in, None
        answers = self.hooks("SessionStart", source=source)
        log("start", job=self.job, session=self.id, source=source, pid=os.getpid(), cwd=os.getcwd(), options=self.options,
            settings=self.settings, agent=self.env.get("HEARTH_AGENT"), config_dir=self.env.get("CLAUDE_CONFIG_DIR"),
            main=self.env.get("AGENT_MAIN_SESSION"), to_learn_its_id=bool(self.job) and source == "startup" and
            "AGENT_MAIN_SESSION" not in self.env, uid=os.getuid(), foo=self.env.get("FOO"), contexts=contexts(answers))
        self.began_in = began_in

    def monitors(self) -> None:
        for directory in self.options["--plugin-dir"]:
            path = Path(directory) / "monitors" / "monitors.json"
            for monitor in json.loads(path.read_text()) if path.exists() else []:
                proc = subprocess.Popen(monitor["command"], shell=True, stdout=subprocess.PIPE, text=True,
                                        env={**self.env, "CLAUDE_CODE_SESSION_ID": self.id}, start_new_session=True)
                self.monitors_running.append(proc)
                threading.Thread(target=self._follow, args=(proc, monitor["description"]), daemon=True).start()

    def _follow(self, proc, description: str) -> None:
        for line in proc.stdout:
            self.events.put(f"<task-notification>\n<summary>Monitor event: \"{description}\"</summary>\n"
                            f"<event>{line.rstrip()}</event>\n</task-notification>")

    def end_background_work(self) -> None:
        while self.monitors_running:
            os.killpg(self.monitors_running.pop().pid, signal.SIGKILL)

    def waiting(self):
        spared = self.env.get("CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP") == "1"
        if there("deaf") or (there("short-of-memory") and not spared):
            self.end_background_work()
        for how, origin in (("typed", {"kind": "human"}), ("sent", None)):
            given = CTRL / how / self.id
            if given.exists():
                text = given.read_text()
                given.unlink()
                return text, origin
        try:
            return self.events.get_nowait(), {"kind": "task-notification"}
        except queue.Empty:
            return None

    def submit(self, prompt: str, prompt_id: str, joined: bool) -> bool:
        answers = self.hooks("UserPromptSubmit", prompt=prompt, prompt_id=prompt_id)
        refusal = next((a for a in answers if a.get("decision") == "block"), None)
        log("refused" if refusal else "prompt", session=self.id, prompt=prompt, prompt_id=prompt_id, joined=joined,
            contexts=contexts(answers))
        return refusal is None

    def turn(self, prompt: str, origin: dict) -> None:
        prompt_id = str(uuid.uuid4())
        if not self.submit(prompt, prompt_id, False):
            return
        self.transcript.parent.mkdir(parents=True, exist_ok=True)
        with open(self.transcript, "a") as f:
            f.write(json.dumps({"type": "user", "promptId": prompt_id, "message": prompt, "origin": origin}) + "\n")
        self.began_in = self.transcript.parent
        self.go_on_while("hold", prompt_id)
        while not self.stopping:
            self.stop_turn(prompt_id)
            if not there("go-on"):
                return
            self.go_on_while("go-on", prompt_id)

    def go_on_while(self, name: str, prompt_id: str) -> None:
        while there(name) and not self.stopping:
            more = self.waiting()
            if more:
                self.submit(more[0], prompt_id, True)
            time.sleep(0.02)

    def stop_turn(self, prompt_id: str) -> None:
        failed = there("fail")
        error = (CTRL / "fail").read_text() or "server_error" if failed else None
        if not there("say-nothing"):
            self.hooks("StopFailure" if failed else "Stop", prompt_id=prompt_id,
                       **({"error": error, "last_assistant_message": f"API Error: {error}"} if failed else
                          {"last_assistant_message": "SECRET-REPLY-TEXT"}))
        log("turn-end", session=self.id, prompt_id=prompt_id, failed=failed)

    def clear(self) -> None:
        self.hooks("SessionEnd", reason="clear")
        time.sleep(0.6)      # the other plugins' hooks, between one session and the next
        self.id, self.began_in = str(uuid.uuid4()), None
        if self.job:
            write_job(self.job, sessionId=self.id)
        self.start("clear")

    def run(self, source: str) -> None:
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stopping", True))
        self.start(source)
        self.monitors()
        while not self.stopping:
            prompt, origin = self.waiting() or (None, None)
            if prompt == "/clear":
                self.clear()
            elif prompt == "/compact":
                self.start("compact")
            elif prompt:
                self.turn(prompt, origin)
            time.sleep(0.02)
        self.end_background_work()
        self.hooks("SessionEnd", reason="other")
        log("end", session=self.id)


def contexts(answers: list) -> list:
    return [a["hookSpecificOutput"]["additionalContext"] for a in answers
            if "additionalContext" in a.get("hookSpecificOutput", {})]


def folder() -> Path:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", str(CTRL / "config")))
    return config / "projects" / os.getcwd().replace("/", "-")


def transcripts(session: str) -> list:
    return list(folder().parent.glob(f"*/{session}.jsonl"))


def job_of(job: str) -> dict:
    return json.loads((CTRL / "jobs" / job).read_text())


def write_job(job: str, **values) -> None:
    path = CTRL / "jobs" / job
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(f".{job}.{os.getpid()}")
    tmp.write_text(json.dumps({**(job_of(job) if path.exists() else {"id": job}), **values}))
    tmp.replace(path)


def alive(pid) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def background(options: dict) -> int:
    if there("untrusted"):
        print(f"Workspace not trusted. Run `claude` in {os.getcwd()} once and accept the trust prompt, then retry.",
              file=sys.stderr)
        return 1
    resume = options.get("--resume")
    listed = [p.name for p in (CTRL / "jobs").glob("[!.]*")] if there("jobs") else []
    session = str(uuid.uuid4()) if not resume or any(job_of(j)["sessionId"] == resume for j in listed) else resume
    job = session[:8]
    write_job(job, sessionId=session, name=options.get("--name"), pid=None, state="failed", options=options)
    if not resume or transcripts(resume):
        spawn(job)
    print(f"backgrounded · {job} · {options.get('--name')} (idle — send a prompt to start)")
    return 0


def spawn(job: str) -> None:
    # Twice removed, as the real one is: a session is no child of the command that started it.
    if there("stillborn"):
        return
    if os.fork() == 0:
        os.setsid()
        log("starting", job=job, options=job_of(job)["options"], cwd=os.getcwd())
        subprocess.Popen([sys.executable, __file__, "__session", job],
                         env={k: v for k, v in os.environ.items() if k in INHERITED}, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os._exit(0)
    os.wait()


def parse(argv: list) -> dict:
    options: dict = {"--plugin-dir": []}
    i = 0
    while i < len(argv):
        if argv[i] == "--plugin-dir":
            options[argv[i]].append(argv[i + 1])
        elif argv[i] in VALUE_OPTIONS:
            options[argv[i]] = argv[i + 1]
        i += 2 if argv[i] in VALUE_OPTIONS else 1
    return options


def main(argv: list) -> int:
    while argv[:1] == ["--plugin-dir"]:      # options before the subcommand, as Claude Code takes them
        argv = argv[2:]
    if argv[:1] == ["plugin"]:
        return plugin_command(argv[1:])
    if argv[:2] == ["auth", "status"]:
        print(json.dumps({"loggedIn": not there("signed-out"), "loginExpiresAt": (CTRL / "expires").read_text()}
                         if there("expires") else {"loggedIn": not there("signed-out")}))
        return 1 if there("signed-out") else 0
    if argv[:1] == ["agents"]:
        jobs = [job_of(p.name) for p in (CTRL / "jobs").glob("[!.]*")] if there("jobs") else []
        print(json.dumps([{**j, "pid": j["pid"] if alive(j["pid"]) else None} for j in jobs]))
        return 0
    if argv[:1] == ["attach"]:
        log("attach", job=argv[1], config_dir=os.environ.get("CLAUDE_CONFIG_DIR"))
        return 0
    if argv[:1] == ["stop"]:
        pid = job_of(argv[1])["pid"]
        if alive(pid):
            os.kill(pid, signal.SIGTERM)
        return 0
    if argv[:1] == ["respawn"]:
        if alive(job_of(argv[1])["pid"]):
            print(f"session {argv[1]} is running", file=sys.stderr)
            return 1
        spawn(argv[1])
        print(f"restarted {argv[1]}")
        return 0
    if argv[:1] == ["rm"]:
        (CTRL / "jobs" / argv[1]).unlink()
        return 0
    if argv[:1] == ["__session"]:
        write_job(argv[1], pid=os.getpid(), state="working")
        options = job_of(argv[1])["options"]
        Session(options, argv[1]).run("resume" if "--resume" in options else "startup")
        return 0
    if "--bg" in argv:
        return background(parse(argv))
    Session(parse(argv)).run("startup")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
