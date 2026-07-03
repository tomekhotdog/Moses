# Moses Loop TUI — Detach/Attach, Colours, Demo Mode Design

## Research

Three follow-ups after the first real campaign:

1. **Lifecycle coupling.** `moses loop watch` spawns `ralph.sh` as a child and the
   CLI's `finally` terminates it on exit (`cli.py` reap block). So quitting the
   dashboard kills the campaign — an accidental `q` stopped a live run. Completion
   is currently detected via `process.poll()`.
2. **No colour.** The dashboard is monochrome; the user wants a soft pastel theme.
3. **No way to exercise the UI without a real campaign** (which needs a logged-in
   `claude`), making UI iteration slow and auth-dependent.

The harness already writes `status.json` per phase, ending at `phase == "done"` —
a clean, engine-independent completion signal we can use instead of the owned
subprocess handle.

## Problem

- A campaign should survive the dashboard closing; the UI should be able to
  **attach** to an already-running campaign and **detach** without killing it.
- The dashboard should look intentional (pastel palette).
- We need a **demo mode** that animates a fake campaign so the UI can be developed
  and tested with no harness, no `claude`, no git.

## Solution

### A. Detach / attach lifecycle

- **Detached spawn.** `loop_spawn` starts the harness with
  `start_new_session=True` (its own process group, detached from the controlling
  terminal). When the watch process later exits, the harness is reparented to
  init and keeps running — no zombie, no kill.
- **Pidfile.** After spawning, the CLI writes `<state-dir>/harness.pid`
  (the harness process-group leader pid). Helpers in `loop_runner`:
  `write_pidfile`, `read_pidfile`, `harness_running(paths)` (pidfile present AND
  `os.kill(pid, 0)` succeeds — tolerant of stale pidfiles).
- **`loop watch` modes:**
  - If a harness is already running (or `--attach`): **attach** — do not spawn,
    do not write a pidfile, do not kill on quit. Pure viewer.
  - Otherwise: **spawn detached** + write pidfile. On quit the UI simply exits;
    the campaign continues. The command prints how to reattach / stop.
  - `--attach` with nothing running still opens the viewer on the (possibly
    finished) campaign; errors only if there is no campaign at all.
- **`moses loop stop --worktree <wt>`** — read the pidfile, `os.killpg(pid,
  SIGTERM)`, wait briefly, `SIGKILL` if still alive, remove the pidfile. Tolerant
  of a missing/stale pidfile ("no running campaign").
- **Completion signal.** The app no longer needs the owned subprocess. Add
  `CampaignState.finished` = (`status.json` exists and `phase == "done"`). The app
  pushes the summary screen when `finished` becomes true. Quitting mid-run is a
  detach, not a completion, so it shows no summary. `MosesLoopApp` drops its
  `process` parameter; the CLI drops the reap `finally`.

### B. Pastel colour theme

A soft palette applied via the App's Textual CSS (design tokens + literal
pastels), kept legible on dark terminals:
- mint `#a8e6cf`, periwinkle `#aec6ff`, lavender `#d5c6ff`, peach `#ffd8a8`,
  soft-rose `#ffb3ba`, soft-green `#b5e8b0`.
- Panel borders tinted per region (stats/current/right/log), header + footer
  accented. Markers coloured: `✓` soft-green, `revert`/`◀ regression` soft-rose,
  positive Δ / gain green, negative Δ rose. The spinner and phase label accented.
- DataTable/Static content colouring uses Rich markup already flowing through
  `Static.update` and per-cell `Text` in the table.

### C. Demo mode

`moses loop watch --demo` runs the dashboard against a **scripted fake campaign**
with no harness/claude/git:
- New `loop_demo.py` with a `DemoDriver` that, given a temp state dir, writes an
  evolving `campaign.json` / `status.json` / `verdict.json` / `loop.log` on a
  background daemon thread: baseline → several iterations (including one revert),
  cycling phases (`judging→engine→verifying→committing/cooldown`) with realistic
  timing, rule scores drifting upward, ending at `status.phase == "done"`.
- The CLI creates a temp state dir under the system temp, starts the driver
  thread, and runs `MosesLoopApp` against it. Because everything flows through the
  real `read_state`, demo exercises the real render path; completion uses the same
  `finished` signal, so the summary screen appears at the end.
- No git → empty diffstat is fine; the driver fakes commit *subjects* (shown in
  the diff header) but not a real diffstat.

## Implementation Decisions

- `finished` is derived purely from `status.json`; a crashed harness (no `done`)
  simply stops updating — the log shows the error; no false summary.
- `loop_spawn` detaching (`start_new_session=True`) is the only behaviour change to
  the spawn; `loop_run` (blocking headless) is untouched.
- Pidfile stores the child's pid; with `start_new_session=True` that pid is the
  process-group leader, so `killpg` stops bash + its `claude` children.
- All new render/data logic stays in pure helpers or the tolerant reader; the
  demo driver is the only new stateful/threaded piece and is isolated in its own
  module.

## Testing Decisions

- **Reader:** `finished` true when status phase done, false otherwise/missing.
- **loop_runner:** `harness_running` false for stale/missing pidfile, true for a
  live pid (use the current process pid in a test); `loop_stop` on no pidfile
  returns the "nothing running" message; `loop_spawn` passes
  `start_new_session=True` (assert via monkeypatched Popen).
- **CLI:** `loop watch --attach` on a running campaign does not spawn; default
  spawn writes a pidfile and does NOT kill on exit; `loop stop` calls killpg.
  (Rewrite the existing watch-CLI tests to the new detached/attach behaviour.)
- **App:** summary appears when `finished`; `--demo`/driver produces a valid
  evolving state that `read_state` parses and the app mounts against.
- **Demo driver:** unit-test that after N ticks the written `campaign.json`/
  `status.json` are valid and progress (iterations grow; ends `done`).
- **Behaviour preservation:** full suite green; headless `loop run` unchanged.

## Out of Scope

- Multiple concurrent campaigns per worktree (one pidfile per state dir).
- Remote/over-network attach.
- Persisting a chosen colour theme to config (single built-in pastel palette).
- Pause/resume (still deferred).
