# Loop TUI — Detach/Attach, Colours, Demo Plan

> **For Claude:** implement task-by-task with TDD; commit each; keep the reader crash-proof and refresh_state exception-safe.

**Design:** `docs/plans/2026-07-03-loop-tui-detach-colours-demo-design.md`
Tests: `uv run pytest`. Full-suite check: `uv run pytest -q -p no:cacheprovider` (foreground `uv run pytest` intermittently hangs here). Commit to `main`.

---

### Task 1 — Reader `finished`; app completes via it (drop `process`)
**Depends on:** none

- `loop_watch.py`: add `finished: bool` to `CampaignState`. Compute in `read_state`:
  `status = _read_json(state_dir/"status.json"); finished = bool(status) and status.get("phase") == "done"`. Pass in BOTH constructor sites (early return: `finished=False`). (`_current_iteration` already returns None on done.)
- `loop_tui.py`: `MosesLoopApp.__init__` drops `process`; completion in `refresh_state` becomes `if not self._finished and s.finished: self._finished = True; self.push_screen(SummaryScreen(s))`. Remove the `self._process` field/usage.
- Tests: reader — `finished` true when status phase done, false when missing/other. tui — update the async smoke construction (no `process=`); add a test that mounting against a `status.json` phase=="done" fixture yields `read_state(...).finished is True`.

Commit: `feat(loop): status-driven completion (CampaignState.finished); app drops owned process`

---

### Task 2 — Detached spawn + pidfile + `loop_stop`
**Depends on:** none

- `loop_runner.py`:
  - `loop_spawn`: add `start_new_session=True` to the `Popen(...)` call.
  - Add `PIDFILE = "harness.pid"` handling:
    ```python
    def write_pidfile(paths: CampaignPaths, pid: int) -> None:
        (paths.state_dir / "harness.pid").write_text(str(pid), encoding="utf-8")

    def read_pidfile(paths: CampaignPaths) -> int | None:
        try:
            return int((paths.state_dir / "harness.pid").read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def _pid_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except (OSError, ProcessLookupError):
            return False
        return True

    def harness_running(paths: CampaignPaths) -> bool:
        pid = read_pidfile(paths)
        return pid is not None and _pid_alive(pid)

    def loop_stop(*, worktree, state_dir_name=".moses") -> str:
        import signal, time
        paths = _resolve_state(worktree, state_dir_name)
        pid = read_pidfile(paths)
        if pid is None or not _pid_alive(pid):
            (paths.state_dir / "harness.pid").unlink(missing_ok=True)
            return "no running campaign"
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError:
            pass
        for _ in range(20):
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
        if _pid_alive(pid):
            try: os.killpg(pid, signal.SIGKILL)
            except OSError: pass
        (paths.state_dir / "harness.pid").unlink(missing_ok=True)
        return f"stopped campaign (pid {pid})"
    ```
- Tests (`tests/integration/test_loop_spawn.py` / new): `harness_running` false when no pidfile; true when pidfile holds `os.getpid()`; `loop_stop` returns "no running campaign" with no pidfile; `loop_spawn` builds `Popen` with `start_new_session=True` (assert via monkeypatched Popen capturing kwargs).

Commit: `feat(loop): detached harness + pidfile + loop_stop`

---

### Task 3 — CLI `loop watch` attach/detach + `loop stop`
**Depends on:** Task 1, Task 2

- `cli.py` `loop_watch_cmd`: add `--attach` flag. Logic:
  - resolve/auto-init as today.
  - `running = loop_runner.harness_running(paths)`.
  - if `attach or running`: do NOT spawn (attach/view). (If `--attach` and no campaign at all → SystemExit as today.)
  - else: `proc = loop_runner.loop_spawn(...); loop_runner.write_pidfile(paths, proc.pid)`; echo a hint: "campaign running (pid …); quit the dashboard to detach; `moses loop stop --worktree <wt>` to end it".
  - construct `MosesLoopApp(state_dir=paths.state_dir, max_iterations=…)` (no process); `.run()`. **Remove the reap `finally`** — detached harness must survive.
- Add `@loop.command("stop")` (`--worktree`, `--state-dir`) → `click.echo(loop_runner.loop_stop(...))`.
- Rewrite `tests/integration/test_loop_watch_cli.py`: default `watch` spawns (detached) + writes a pidfile + does NOT kill on exit (assert no terminate call); `--attach` when `harness_running` monkeypatched true does NOT spawn; `loop stop` invokes loop_stop. Keep MosesLoopApp monkeypatched.

Commit: `feat(cli): loop watch attach/detach; loop stop`

---

### Task 4 — Pastel colour theme
**Depends on:** Task 1 (compose stable)

- `loop_tui.py` CSS: introduce pastel border/accent colours per panel (stats/current/#right/#log), tint Header/Footer. Colour markers: wrap `✓` in `[#b5e8b0]…[/]`, `revert` and the `◀` target in `[#ffb3ba]…[/]`; colour positive Δ green / negative rose in `breakdown_text`; colour the gain sign in `stats_text`. Keep helpers pure (they already return markup strings).
- Update the two affected pure-helper tests only if they assert exact substrings that now carry markup — assert on the visible token (e.g. `"◀"`, `"+10.0"`) which still appears inside the markup. Keep the async smoke.

Commit: `feat(loop): pastel colour theme for the dashboard`

---

### Task 5 — Demo mode
**Depends on:** Task 1

- New `src/moses/loop_demo.py`: `DemoDriver(state_dir)` with `.start()` (daemon thread) and `.tick()`-style scripted progression writing `campaign.json`/`status.json`/`verdict.json`/`loop.log`; a pure `demo_script()` returning the sequence of (campaign, status, verdict, log-lines) frames so it is unit-testable without threads/sleeps. Frames: baseline → 4 iterations (one a revert) with phases cycling and rule scores drifting up → final `status.phase == "done"`.
- `cli.py` `loop_watch_cmd`: add `--demo` flag. When set: make a temp state dir (`tempfile.mkdtemp`), start `DemoDriver`, run the app against it (no spawn, no pidfile, no git). 
- Tests: `demo_script()` yields ≥5 frames, campaigns valid & monotonic iteration count, final frame status done; a `DemoDriver` writes a parseable `campaign.json` after the first frame; app mounts against a demo state dir and `#stats` renders.

Commit: `feat(loop): --demo mode with a scripted fake campaign`

---

### Task 6 — Docs + behaviour preservation
**Depends on:** Tasks 1–5

- README + `docs/spec.md`: document `loop watch --attach`, `loop stop`, `--demo`, and that the campaign now survives the dashboard (detached). Update the CLI list.
- Full suite green (`-p no:cacheprovider`); headless `loop run` unchanged; old campaigns still render.

Commit: `docs: attach/detach, stop, demo; mark plan complete`

## Review
- [x] Per-task TDD + self-review (implemented inline after repeated review-subagent infra failures; each task committed with tests)
- [x] Final verification passed — 210 passed, 1 skipped; demo animates through the real app; detached spawn + attach + stop verified; old campaigns render

## Status: COMPLETE
All six tasks done: T1 status-driven completion (ca16262); T2 detached spawn + pidfile + loop_stop (a787ee5); T3 CLI attach/detach + stop (b81d857); T4 pastel theme (5e40dd5); T5 demo mode (b6ab858); T6 docs.
