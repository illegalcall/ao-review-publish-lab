# Before and after runs for Orchestrator PRs

`lab.py` starts a real Orchestrator daemon and real Claude Code or Codex sessions in a throwaway data folder, and prints what the daemon, GitHub and the worker see. `model.mjs` is a local stand-in for the Anthropic API that can refuse, hang or answer.

Set up, on macOS with `git`, `gh` (signed in), `node`, `python3` and `claude`:

1. Build the two versions to compare: `cd backend && go build -o <this folder>/bin/<name>/ao ./cmd/ao`.
2. Write `bin/<name>/build.json`: `{"what": "main 80108d0531", "tree": "<git tree hash>"}`.
3. Link the Chat runtime: `ln -s <checkout>/frontend/resources/acp-runtime acp-runtime`.

| Command | Shows | Time |
| --- | --- | --- |
| `lab.py submitstep <name> 4370 --prs 10` | #11883: a Chat reviewer sends the exact submit command, three times | 20 s |
| `lab.py limit <name> 4311` | #12177: workers refused with HTTP 429, next to workers that finished | 1 min |
| `lab.py quiet <name> 4320` | #12180: workers whose request never gets an answer | 12 min |
| `lab.py report <name> 4330` | #12184: a worker report with no orchestrator to receive it | 32 min |
| `lab.py anchors <name> 4371 --prs 17` | #12723: a reviewer comments on a deleted line and on a quoted path | 20 s |
| `lab.py submit <name> 4360 --prs 9` | #12723: a refused comment line, its correction, a repeat, four submits at once | 1 min |
| `lab.py chatreview <name> 4380 --prs 11,12` | #12723: real Claude reviews whose `gh` has no login | 1 to 2 min |
| `lab.py reviewers <name> 4350 --prs 15,16` | #12723: one real Claude and one real Codex review | 1 to 2 min |

`chatreview` and `reviewers` use your own Claude and Codex accounts: set `LAB_CLAUDE_CONFIG_DIR` to a signed-in Claude config folder. `--prs` needs a repository you can write to; change `REPO` in `lab.py`.

`quietshot.mjs` took the #12180 preview and bot session list pictures while `lab.py quiet` was running. `lab-quiet.tsx` is the page it opens; it goes in `frontend/src/renderer` next to an HTML file that loads it.

`logs/` has the full output of each run quoted in the pull requests. Files named `main` ran on `main` at 80108d0531 and files named `main-today` on `main` at 1d59aae0ce, both from 24 Dec 2026. Home folder and machine names are replaced.
