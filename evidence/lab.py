#!/usr/bin/env python3
"""Runs one scenario against one build and writes a transcript.

Usage: lab.py <limit|quiet|busy|subagent|report> <build> <port> [--hold <file>]
       lab.py <submit|submitstep|anchors|reviewers|chatreview> <build> <port> --prs 7,8
Real daemon and real agents. limit, quiet, busy, subagent, report, submit and submitstep use a local model server; reviewers and
chatreview use the real Claude and Codex accounts. Nothing is written to a database by hand.
"""
import json, os, re, shutil, signal, sqlite3, subprocess, sys, time, urllib.request
from pathlib import Path

scenario, build, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
hold = Path(sys.argv[sys.argv.index("--hold") + 1]) if "--hold" in sys.argv else None
prs = [int(n) for n in sys.argv[sys.argv.index("--prs") + 1].split(",")] if "--prs" in sys.argv else []
real_agents = scenario in ("reviewers", "chatreview")
REPO = "illegalcall/ao-review-publish-lab"
HOME = Path.home()
E = Path(__file__).resolve().parent
AO = E / "bin" / build / "ao"
run = E / "runs" / f"{scenario}-{build}"
shutil.rmtree(run, ignore_errors=True)
for d in ("data", "run", "claude", "gh"):
    (run / d).mkdir(parents=True)
out = open(run / "transcript.txt", "w")


def say(text=""):
    print(text, flush=True)
    out.write(text + "\n")
    out.flush()


KEY = "sk-ant-lab-000000000000000000000000000000000000"
(run / "claude/.claude.json").write_text(json.dumps({
    "hasCompletedOnboarding": True, "bypassPermissionsModeAccepted": True,
    "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []}}))
(run / "claude/settings.json").write_text(json.dumps({"skipDangerousModePermissionPrompt": True, "promptSuggestionEnabled": False}))

model_port = port + 1000
env = {
    "HOME": str(HOME), "USER": os.environ["USER"], "LOGNAME": os.environ["USER"], "SHELL": "/bin/zsh",
    "TERM": "xterm-256color", "LANG": "en_US.UTF-8", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
    "PATH": f"{HOME}/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
    "AO_DATA_DIR": str(run / "data"), "AO_RUN_FILE": str(run / "run/running.json"), "AO_PORT": str(port),
    "AO_TMUX_SOCKET_NAME": f"aolab{port}", "AO_ACP_RUNTIME_DIR": str((E / "acp-runtime").resolve()),
    "AO_ALLOWED_ORIGINS": f"http://127.0.0.1:{port + 2000}",
    "CLAUDE_CONFIG_DIR": str(run / "claude"), "GH_CONFIG_DIR": str(run / "gh"),
}
if scenario in ("busy", "subagent"):
    # Pi and Codex get their own config folders that point at the local model server.
    for d in ("pi", "codex"):
        (run / d).mkdir()
    (run / "pi/models.json").write_text(json.dumps({"providers": {"anthropic": {"baseUrl": f"http://127.0.0.1:{model_port}"}}}))
    (run / "pi/settings.json").write_text(json.dumps({"defaultProvider": "anthropic", "defaultModel": "claude-sonnet-4-5", "defaultProjectTrust": "always"}))
    (run / "pi/auth.json").write_text(json.dumps({"anthropic": {"type": "api_key", "key": KEY}}))
    (run / "codex/auth.json").write_text(json.dumps({"auth_mode": "apikey", "OPENAI_API_KEY": "sk-lab"}))
    (run / "codex/config.toml").write_text(f"""model = "lab-model"
model_provider = "lab"
check_for_update_on_startup = false
[model_providers.lab]
name = "lab"
base_url = "http://127.0.0.1:{model_port}/v1"
wire_api = "responses"
[tui]
show_tooltips = {os.environ.get("LAB_CODEX_TIPS", "true")}
""")
    env.update(CODEX_HOME=str(run / "codex"))
opencode_env = {}
if scenario == "subagent":
    # OpenCode 1 from opencode1/bin, with its own folders and only the local model server.
    opencode_env = {f"XDG_{k}_HOME": str(run / "opencode" / k.lower()) for k in ("DATA", "CONFIG", "CACHE", "STATE")}
    for d in opencode_env.values():
        Path(d).mkdir(parents=True)
    # The plugin package and model list of an earlier start, so that OpenCode needs no network.
    seed = E / "opencode1/seed"
    (run / "opencode/config/opencode").mkdir()
    (run / "opencode/cache/opencode").mkdir()
    shutil.copy(E / "opencode1/models.json", run / "opencode/cache/opencode/models.json")
    for d in (run / "opencode/config/opencode", run / "repo/.opencode"):
        d.mkdir(parents=True, exist_ok=True)
        for f in ("package.json", "package-lock.json"):
            shutil.copy(seed / f, d / f)
        (d / "node_modules").symlink_to(seed / "node_modules")
    (run / "opencode/config/opencode/opencode.json").write_text(json.dumps({"enabled_providers": ["anthropic"], "model": "anthropic/claude-fable-5-2",
        "small_model": "anthropic/claude-fable-5-2", "autoupdate": False, "share": "disabled",
        "provider": {"anthropic": {"options": {"baseURL": f"http://127.0.0.1:{model_port}/v1", "apiKey": KEY}}}}))
    env.update(opencode_env, PATH=f"{E / 'opencode1/bin'}:{env['PATH']}")
if real_agents:
    account = os.environ["LAB_CLAUDE_CONFIG_DIR"]
    env.update(CLAUDE_CONFIG_DIR=account, CLAUDE_SECURESTORAGE_CONFIG_DIR=account)
if prs:
    # The daemon can write to GitHub; agents get an empty gh config, so their gh has no login.
    env["AO_GITHUB_TOKEN"] = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()


def github(path):
    return json.loads(subprocess.run(["gh", "api", f"repos/{REPO}/{path}?per_page=100"], capture_output=True, text=True, check=True).stdout)


def on_github(pr, run_id=None):
    reviews = [r for r in github(f"pulls/{pr}/reviews") if not run_id or run_id in r["body"]]
    ids = {r["id"] for r in reviews}
    return reviews, [c for c in github(f"pulls/{pr}/comments") if c["pull_request_review_id"] in ids]


started_utc = time.strftime("%H:%M:%S", time.gmtime())  # the account keeps transcripts of earlier runs; read only this one


def worker_messages(sid):
    found = []
    for f in Path(env["CLAUDE_CONFIG_DIR"]).glob(f"projects/*-runs-{scenario}-{build}-data*{sid}/*.jsonl"):
        text = f.read_text()
        if "AO review task" in text:
            continue
        for line in text.splitlines():
            e = json.loads(line)
            c = (e.get("message") or {}).get("content") if e.get("type") == "user" else None
            t = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if b.get("type") == "text")
            if t.strip() and e["timestamp"][11:19] >= started_utc:
                found.append((e["timestamp"][11:19], t))
    return sorted(found)


def reviewer_commands(sid):
    rows = []
    for f in Path(env["CLAUDE_CONFIG_DIR"]).glob(f"projects/*-runs-{scenario}-{build}-data*{sid}/*.jsonl"):
        text = f.read_text()
        if "AO review task" not in text:
            continue
        names = {}
        for line in text.splitlines():
            e = json.loads(line)
            for b in (e.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use" and b["name"] == "Bash":
                    names[b["id"]] = b["input"].get("command", "")
                if isinstance(b, dict) and b.get("type") == "tool_result" and re.search(r"gh api --method POST|ao review submit", names.get(b["tool_use_id"], "")):
                    c = b["content"] if isinstance(b["content"], str) else textof(b["content"])
                    rows.append((e["timestamp"][11:19], names[b["tool_use_id"]].split("<<")[0][:150].replace("\n", " "), " ".join(c.split())[:200]))
    return sorted(r for r in rows if r[0] >= started_utc)


def textof(blocks):
    return " ".join(b.get("text", "") for b in blocks if isinstance(b, dict))


def trigger(sid, harness):
    body = json.dumps({"harness": harness, "rerun": True, "enableAutoInject": True}).encode()
    r = json.load(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/sessions/{sid}/reviews/trigger", body, {"content-type": "application/json"}), timeout=90))
    return r["reviews"][0]["latestRun"]["id"]


def review_run(sid, run_id):
    for r in api(f"sessions/{sid}/reviews")["reviews"]:
        if (r.get("latestRun") or {}).get("id") == run_id:
            return r["latestRun"]
    return {}


def ao(*args, check=False):
    p = subprocess.run([str(AO), *args], env=env, capture_output=True, text=True, timeout=120)
    if check and p.returncode:
        raise SystemExit(f"ao {' '.join(args)}: {p.stdout}{p.stderr}")
    return (p.stdout + p.stderr).strip(), p.returncode


def show(*args):
    text, code = ao(*args)
    say(f"$ ao {' '.join(args)}")
    say(text)
    say(f"[exit {code}]")


def api(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/{path}", timeout=20) as r:
        return json.load(r)


def clock():
    return time.strftime("%H:%M:%S")


if prs:
    subprocess.run(["git", "clone", "-q", f"https://github.com/{REPO}.git", str(run / "repo")], check=True)
    for n in prs:
        subprocess.run(["git", "-C", str(run / "repo"), "fetch", "-q", "origin", f"pull/{n}/head:pr-{n}"], check=True)
else:
    subprocess.run(["git", "init", "-q", "-b", "main", str(run / "repo")], check=True)
    (run / "repo/README.md").write_text("lab\n")
    git = ["git", "-C", str(run / "repo"), "-c", "user.name=lab", "-c", "user.email=lab@example.com"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)

procs = [
    subprocess.Popen(["node", str(E / "model.mjs"), str(model_port), str(run / "model.log"), str(run / "recovered")],
                     env={**os.environ, "LAB_REVIEWER": {"submitstep": "submit", "anchors": "anchors"}.get(scenario, "")}),
    subprocess.Popen([str(AO), "daemon"], env=env, stdout=open(run / "daemon.log", "w"), stderr=subprocess.STDOUT, start_new_session=True),
]


def spawn(name, mode, marker, pr=None, harness="claude-code"):
    # The daemon's OMP model lookup moves Pi's settings.json away, so Pi is told its model here.
    model = ["--model", "anthropic/claude-sonnet-4-5"] if harness == "pi" else ["--model", "anthropic/claude-fable-5-2"] if harness == "opencode" else []
    claim = ["--claim-pr", f"https://github.com/{REPO}/pull/{pr}"] if pr else []
    text, _ = ao("spawn", "--project", "lab", "--name", name, "--harness", harness, "--mode", mode, *model, *claim,
                 "--permission", "bypass-permissions", "--prompt", f"{marker}: please do the task." if not pr else "LAB-OK: this is a lab session. Change no files. Reply with the word OK.", check=True)
    return re.search(r"spawned session (\S+)", text).group(1)


def wait_for(what, test, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if test():
                return True
        except Exception:
            pass
        time.sleep(1)
    say(f"!! {clock()} timed out waiting for {what}")
    return False


def model_log():
    p = run / "model.log"
    return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []


def session(sid):
    d = api(f"sessions/{sid}")
    return d.get("session", d)


def table():
    t0 = time.time()
    say(f"\n{clock()} the model server accepted the silent requests and will never answer")
    wide = scenario == "subagent"
    if wide:
        say("\n".join(f"  [{n}] {l}" for n, l in enumerate(workers, 1)))
    say(f"{'time':9}{'min':>4}  " + "".join(f"{f'[{n}]':10}" if wide else f"{l:34}" for n, l in enumerate(workers, 1)))
    while True:
        minute = (time.time() - t0) / 60
        cells = []
        for sid in workers.values():
            a = session(sid)["activity"]
            stalled = a.get("turnStalled", session(sid).get("turnStalled"))
            silent = a.get("turnSilentForMs", session(sid).get("turnSilentForMs"))
            cells.append(f"QUIET {silent // 60000}" if stalled and wide else a["state"] + ( f" QUIET {silent / 60000:.1f} min" if stalled else ""))
        say(f"{clock():9}{minute:4.0f}  " + "".join(f"{c:{10 if wide else 34}}" for c in cells))
        if minute >= (12 if wide else float(os.environ.get("LAB_MINUTES", 12))):
            break
        time.sleep(60 - (time.time() - t0) % 60)


try:
    if not wait_for("the daemon", lambda: api("identity"), 40):
        raise SystemExit("daemon did not start")
    head = json.loads((E / "bin" / build / "build.json").read_text())
    say(f"scenario {scenario} | build {build}: {head['what']} | tree {head['tree'][:12]}")
    say(f"started {time.strftime('%d %b %Y %H:%M:%S')} IST | {subprocess.run(['claude', '--version'], env=env, capture_output=True, text=True).stdout.strip()}")
    ao("project", "add", "--path", str(run / "repo"), "--id", "lab", "--default-branch", "main", "--worker-agent", "claude-code", "--orchestrator-agent", "claude-code", check=True)
    if not real_agents:
        ao("project", "set-config", "lab", *[f"--env={k}={v}" for k, v in {
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{model_port}", "ANTHROPIC_API_KEY": KEY,
        "API_TIMEOUT_MS": "7200000", "BASH_MAX_TIMEOUT_MS": "3600000",
        **({"PI_CODING_AGENT_DIR": str(run / "pi"), "CODEX_HOME": str(run / "codex")} if scenario in ("busy", "subagent") else {}), **opencode_env}.items()], check=True)

    if scenario == "limit":
        workers = {"5-hour limit (terminal)": spawn("Limit terminal", "tui", "LAB-1308"), "rate limit (terminal)": spawn("Rate terminal", "tui", "LAB-1302"),
                   "finished (terminal)": spawn("Finished terminal", "tui", "LAB-OK"), "5-hour limit (chat)": spawn("Limit chat", "chat", "LAB-1308"),
                   "finished (chat)": spawn("Finished chat", "chat", "LAB-OK")}

        def table(title):
            say(f"\n-- {clock()} {title}")
            for label, sid in workers.items():
                s = session(sid)
                say(f"{label:26} state={s['activity']['state']:8} status={s.get('displayStatus')!s:8} usageLimit={json.dumps(s.get('usageLimit'))}")

        wait_for("two 429 kinds and both finished turns", lambda: sum(e["status"] == 429 for e in model_log()) >= 3 and sum(e["marker"] == "LAB-OK" and e["agentTurn"] for e in model_log() if e["status"] == 200) >= 2, 90)
        wait_for("every worker to stop", lambda: all(session(s)["activity"]["state"] == "idle" for s in workers.values()), 60)
        time.sleep(8)
        say("\nHTTP answers the model server gave Claude Code:")
        for e in model_log():
            if e["status"] == 429:
                say(f"  {e['at']} HTTP 429 {e['body']}")
        table("what Orchestrator says about each worker")
        if hold:
            Path(f"{hold}.ready").touch()
            wait_for("the screenshot", lambda: hold.exists(), 240)
        (run / "recovered").touch()
        for sid in (workers["5-hour limit (terminal)"], workers["5-hour limit (chat)"]):
            ao("send", "--session", sid, "--message", "The limit has reset, please continue.")
        wait_for("both limited workers to answer again", lambda: sum(e["marker"] == "LAB-1308" and e["status"] == 200 and e["agentTurn"] for e in model_log()) >= 2, 60)
        time.sleep(8)
        table("after the limit reset and one new message to each limited worker")

    if scenario == "subagent":
        cases = {"long command": "LAB-TOOL", "subagent in long command": "LAB-SUB", "background subagent in long command": "LAB-SUBBG", "subagent never answered": "LAB-SUBHANG", "silent": "LAB-HANG"}
        kinds = (("claude-code", "chat"), ("claude-code", "tui"), ("codex", "chat")) if "only" not in head else ()
        workers = {f"{h} {mode}: {case}": spawn(f"{h} {mode} {case}", mode, marker, harness=h) for h, mode in kinds for case, marker in cases.items() if h == "claude-code" or marker != "LAB-SUBBG"}
        workers["opencode 1 chat: subagent in long command"] = spawn("opencode subagent", "chat", "LAB-SUB", harness="opencode")

        def rows():
            db = sqlite3.connect(f"file:{run / 'data/ao.db'}?mode=ro", uri=True)
            q = """SELECT c.current_session_id, a.kind, a.status, CASE WHEN json_valid(a.detail_json) THEN json_extract(a.detail_json, '$.toolKind') END, a.updated_at
                   FROM conversation_activities a JOIN conversations c ON c.id = a.conversation_id WHERE a.status IN ('running', 'pending') ORDER BY a.sequence"""
            for sid, kind, status, tool, at in db.execute(q).fetchall():
                label = next((l for l, w in workers.items() if w == sid), sid)
                say(f"  {label:48} kind={kind} status={status} toolKind={tool} updated_at={at}")
            db.close()

        hangs, commands = (6, 9) if len(workers) > 1 else (0, 1)
        wait_for(f"{hangs} silent model requests and {commands} long commands", lambda: sum(e["marker"] == "LAB-HANG" and e["status"] == "accepted, never answered" for e in model_log()) >= hangs and sum(e.get("answer") == "sleep 1500" for e in model_log()) >= commands, 120)
        time.sleep(3)
        say("\nunfinished activities stored for each worker:")
        rows()
        before = len(model_log())
        table()
        say("\nunfinished activities stored for each worker:")
        rows()
        say(f"\n$ ao session ls -p lab\n{ao('session', 'ls', '-p', 'lab')[0].strip()}")
        say("model requests after minute 0:")
        for e in model_log()[before:]:
            say(f"  {e['at']} {e['marker']} {e.get('api', 'messages')} {e['status']} {e.get('answer', '')}")

    if scenario in ("quiet", "busy"):
        workers = {"silent (terminal)": spawn("Silent terminal", "tui", "LAB-HANG"), "silent (chat)": spawn("Silent chat", "chat", "LAB-HANG"),
                   "long command (terminal)": spawn("Long command", "tui", "LAB-TOOL"), "finished (terminal)": spawn("Finished", "tui", "LAB-OK")}
        wait_for("both silent turns and the command to start", lambda: sum(e["marker"] == "LAB-HANG" for e in model_log()) >= 2 and any(e["marker"] == "LAB-TOOL" for e in model_log()), 90)
        if scenario == "busy":
            workers.pop("finished (terminal)")
            for harness in ("claude-code", "pi", "codex"):
                workers[f"busy {harness} (terminal)"] = spawn(f"Busy {harness}", "tui", "LAB-BUSY", harness=harness)

            def steps():
                got = [e for e in model_log() if e["marker"] == "LAB-BUSY" and e.get("agentTurn")]
                return {"codex": sum(e.get("api") == "responses" for e in got), "pi": sum(e.get("model") == "claude-sonnet-4-5" for e in got),
                        "claude-code": sum(e.get("api") != "responses" and e.get("model") != "claude-sonnet-4-5" for e in got)}

            wait_for("each busy worker to run its second command", lambda: all(n >= 2 for n in steps().values()), 90)
            say(f"commands started: {steps()}")
            if steps()["codex"] < 2:
                raise SystemExit("setup failed")
        table()
        if scenario == "busy":
            say(f"\ncommands each busy worker started, about one every 25 seconds: {steps()}")
        say("\nturnSilentForMs as the daemon sends it, read every 10 seconds:")
        for _ in range(1 if "LAB_MINUTES" in os.environ else 8):
            say(f"{clock():9}" + "".join(f"{l}: {session(workers[l]).get('turnSilentForMs') or session(workers[l])['activity'].get('turnSilentForMs')}    " for l in ("silent (terminal)", "silent (chat)")))
            time.sleep(10)
        alive = subprocess.run(["pgrep", "-f", str(run / "data")], capture_output=True, text=True).stdout.split()
        say(f"\nprocesses of this lab still running (nothing was stopped): {len(alive)}")
        for who, binary in (("this build", AO), ("the previous head", os.environ.get("LAB_OLD_AO"))):
            for args in (["session", "ls", "-p", "lab"], ["session", "get", workers["silent (terminal)"]], ["session", "top"]) if binary else ():
                p = subprocess.run([str(binary), *args], env=env, capture_output=True, text=True, timeout=120)
                say(f"\n$ ao {' '.join(args)}   ({who})\n{(p.stdout + p.stderr).strip()}\n[exit {p.returncode}]")
        if hold:
            Path(f"{hold}.ready").touch()
            wait_for("the screenshot", lambda: hold.exists(), 240)

    if scenario == "report":
        worker = spawn("Login fix", "tui", "LAB-REPORT")
        wait_for("Claude Code to run ao report", lambda: any(e["marker"] == "LAB-REPORT" and e["answer"] == "Done." for e in model_log()), 90)
        t0 = time.time()
        say(f"\n{clock()} worker {worker} ran `ao report --done`; project lab has no orchestrator to receive it")
        for target in (0.5, 22.5, 27):
            time.sleep(max(0, t0 + target * 60 - time.time()))
            say(f"\n-- {clock()}, {target} min after the report")
            text, code = ao("doctor")
            section = re.search(r"(?ms)^Deliveries:.*?(?=^\S+.*:$|\Z)", text)
            say(f"$ ao doctor   (Deliveries section)\n{section.group(0).strip() if section else '(ao doctor has no Deliveries section)'}\n[exit {code}]")
        show("report", "log", "--session", worker)
        body = json.dumps({"projectId": "lab", "mode": "tui", "approvalMode": "bypass-permissions"}).encode()
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/orchestrators", body, {"content-type": "application/json"}), timeout=60).read()
        say(f"\n{clock()} started an orchestrator for the project")
        if "report log" in ao("report", "--help")[0] or "log " in ao("report", "--help")[0]:
            wait_for("the report to be delivered", lambda: "acknowledged" in ao("report", "log", "--session", worker, "--limit", "4")[0], 420)
        show("report", "log", "--session", worker, "--limit", "4")
        text, code = ao("doctor")
        section = re.search(r"(?ms)^Deliveries:.*?(?=^\S+.*:$|\Z)", text)
        say(f"$ ao doctor   (Deliveries section)\n{section.group(0).strip() if section else '(ao doctor has no Deliveries section)'}\n[exit {code}]")
    if scenario == "submit":
        pr = prs[0]
        worker = spawn("Submit worker", "tui", "LAB-OK", pr)
        say(f"PR {pr} before: {len(on_github(pr)[0])} reviews on GitHub")
        base = ["review", "submit", "--session", worker, "--verdict", "changes_requested", "--body", str(run / "body.md")]
        (run / "body.md").write_text("Requesting changes. The helper returns the wrong value.\n")
        comment = lambda line: ["--comment-path", "calc.py", "--comment-line", str(line), "--comment-body", "[P2] Returns the wrong value for this input."]

        def result(run_id):
            r = review_run(worker, run_id)
            reviews, comments = on_github(pr, run_id)
            say(f"   recorded: verdict={r.get('verdict')} publishState={r.get('publishState')} githubReviewId={r.get('githubReviewId')!r}")
            say(f"   on GitHub for this run: {len(reviews)} review(s), {len(comments)} inline comment(s) {[c['path'] + ':' + str(c['line']) for c in comments]}")

        run_id = trigger(worker, "claude-code")
        wait_for("the reviewer to be running", lambda: review_run(worker, run_id).get("status") == "running", 60)
        if "comment-path" not in ao("review", "submit", "--help")[0]:
            say("\n1. The reviewer could not post, so it submits without a review id (all this build offers):")
            show(*base, "--run", run_id)
            time.sleep(20)
            result(run_id)
        else:
            say("\n1. Submit with a comment on a line that is not in the diff:")
            show(*base, "--run", run_id, *comment(999))
            result(run_id)
            say("\n2. Same command with the line corrected:")
            show(*base, "--run", run_id, *comment(8))
            result(run_id)
            say("\n3. The same command once more:")
            show(*base, "--run", run_id, *comment(8))
            result(run_id)
            say("\n4. A new pass, submitted by 4 processes at the same moment:")
            run_id = trigger(worker, "claude-code")
            wait_for("the reviewer to be running", lambda: review_run(worker, run_id).get("status") == "running", 60)
            many = [subprocess.Popen([str(AO), *base, "--run", run_id, *comment(8)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(4)]
            for p in many:
                say("   " + p.communicate(timeout=90)[0].strip() + f" [exit {p.returncode}]")
            time.sleep(5)
            result(run_id)

    if scenario in ("submitstep", "anchors"):
        worker = spawn("Reviewed worker", "tui", "", prs[0])
        wait_for("the worker to answer", lambda: session(worker)["activity"]["state"] == "idle", 60)
        for attempt in range(1, 4 if scenario == "submitstep" else 2):
            run_id = trigger(worker, "claude-code")
            wait_for("the review to end", lambda: review_run(worker, run_id).get("status") in ("completed", "failed"), 60)
            got = review_run(worker, run_id)
            say(f"\n{clock()} pass {attempt}, run {run_id}: status={got.get('status')} reason={got.get('failureReason')} verdict={got.get('verdict')!r}")
            for at, cmd, res in [r for r in reviewer_commands(worker) if run_id in r[1]]:
                say(f"   {at}Z  {cmd}\n             -> {res}")
            if scenario == "anchors":
                reviews, comments = on_github(prs[0], run_id)
                say(f"   on GitHub for this run: {len(reviews)} review(s) {[x['html_url'] for x in reviews]}")
                for c in comments:
                    say(f"      {c['side']} {c['path']}:{c['line'] or c['original_line']}  {c['body'].splitlines()[0]}")

    if real_agents:
        plan = [("claude-code", n) for n in prs] if scenario == "chatreview" else [("claude-code", prs[0]), ("codex", prs[1])]
        workers = [(h, n, spawn(f"{h} PR {n}", "tui", "", n)) for h, n in plan]
        wait_for("the workers to answer", lambda: all(session(w)["activity"]["state"] == "idle" for _, _, w in workers), 60)
        started = [(h, n, w, trigger(w, h)) for h, n, w in workers]
        say(f"{clock()} reviews started")
        wait_for("the reviews to end", lambda: all(review_run(w, r).get("status") in ("completed", "failed") for _, _, w, r in started), 420)
        time.sleep(30)
        for h, n, w, r in started:
            got = review_run(w, r)
            reviews, comments = on_github(n, r)
            say(f"\n== {h} review of PR {n}, run {r}")
            for at, cmd, res in reviewer_commands(w) if h == "claude-code" else []:
                say(f"   {at}Z  {cmd}\n             -> {res}")
            say(f"   recorded: status={got.get('status')} reason={got.get('failureReason')} verdict={got.get('verdict')!r} publishState={got.get('publishState')} githubReviewId={got.get('githubReviewId')!r}")
            say(f"   on GitHub for this run: {len(reviews)} review(s) {[x['html_url'] for x in reviews]}, {len(comments)} inline {[c['path'] + ':' + str(c['line']) for c in comments]}")
            msgs = [m for m in worker_messages(w) if "lab session" not in m[1]]
            say(f"   the worker received: {len(msgs)} message(s)")
            for at, t in msgs:
                say(f"      {at}Z {' '.join(t.split())}")
finally:
    try:
        for s in api("sessions").get("sessions", []):
            ao("session", "kill", s["id"])
    except Exception as err:
        say(f"cleanup: {err}")
    ao("stop")
    time.sleep(1)
    for p in procs:
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
    say(f"\nfinished {clock()}")
