"""Command-line interface for Moses.

Commands:
  moses judge <path> ...        run the scorer, print/emit a Verdict
  moses compare <before> <after> ...
                                what changed between two saved Verdicts
  moses prompt <N> [path]       print the per-Commandment refactoring brief,
                                and its Violations in the tree at path
  moses headroom <path> ...     how far each unit is from a Budget cliff
  moses loop init|run|check|status ...

The exit codes are what a CI gate reads: ``judge`` fails (1) only a Score
under ``--fail-under``, ``compare`` only a change that made something worse;
both exit 2 when they cannot answer.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import click

from . import __version__
from .config import Config, ConfigError
from .engine import run as engine_run

# The cliffs `moses headroom` lists unless told --top N or --all.
HEADROOM_SHOWN = 15


@click.group()
@click.version_option(__version__, "-V", "--version", prog_name="moses")
def main() -> None:
    """Moses — a code quality oracle for Python."""


@main.command()
@click.argument("path", type=click.Path(exists=True))
@click.option(
    "--config",
    "config_file",
    type=click.Path(exists=True, dir_okay=False),
    help="A pyproject.toml with [tool.moses], or a moses.toml; found upward from PATH when not given.",
)
@click.option("--enable", "enable", multiple=True, type=int, metavar="N", help="Re-enable Commandment N, disabled in the config file.")
@click.option("--disable", "disable", multiple=True, type=int, metavar="N", help="Disable Commandment N.")
@click.option("--exclude", "exclude", multiple=True, metavar="GLOB", help="Leave out the files GLOB matches.")
@click.option("--json", "json_out", type=click.Path(), metavar="FILE", help="Write the Verdict as JSON to FILE (what `moses compare` reads).")
@click.option("--html", "html_out", type=click.Path(), metavar="FILE", help="Write the HTML report to FILE.")
@click.option("--deep", is_flag=True, help="Enable opt-in slow rules (mutation #20).")
@click.option("--quiet", is_flag=True, help="Print no report (the --fail-under line is still printed).")
@click.option(
    "--fail-under",
    "fail_under",
    type=click.FloatRange(0, 100),
    metavar="N",
    help="Exit 1 when the Score is under N (0-100).",
)
@click.option(
    "--strict",
    is_flag=True,
    help="Make --fail-under read the strict Score, which counts suppressed Violations.",
)
def judge(
    path: str,
    config_file: str | None,
    enable: tuple[int, ...],
    disable: tuple[int, ...],
    exclude: tuple[str, ...],
    json_out: str | None,
    html_out: str | None,
    deep: bool,
    quiet: bool,
    fail_under: float | None,
    strict: bool,
) -> None:
    """Judge the source tree at PATH and report a Score and Grade.

    \b
    Exit codes:
      0  judged, whatever the Grade, and not under --fail-under
      1  the Score (with --strict, the strict Score) is under --fail-under
      2  a usage or configuration error, or nothing measured (no Score)
    """
    if strict and fail_under is None:
        raise click.UsageError("--strict says which Score --fail-under reads; give --fail-under N")
    config = _discovered(path, config_file).with_overrides(
        enable=list(enable),
        disable=list(disable),
        exclude=list(exclude),
        deep=deep or None,
    )

    verdict = engine_run(path, config)

    if json_out:
        Path(json_out).write_text(
            json.dumps(verdict.to_dict(), indent=2, sort_keys=False) + "\n",
            encoding="utf-8",
        )
    if html_out:
        from .report.html import render_html

        Path(html_out).write_text(render_html(verdict), encoding="utf-8")

    if not quiet:
        from .report.terminal import render_terminal

        render_terminal(verdict)

    sys.exit(_gate(verdict, fail_under, strict))


def _gate(verdict, fail_under: float | None, strict: bool) -> int:
    """``judge``'s exit code: 2 when there is no Score, 1 when the Score
    ``--fail-under`` reads (at two decimals, as saved) is under it, else 0.
    The message names which Score was compared."""
    if verdict.score is None:
        click.echo("moses: nothing measured: no Score (no Python file Moses could judge)", err=True)
        return 2
    if fail_under is None:
        return 0
    name, score = ("strict Score", verdict.strict_score) if strict else ("Score", verdict.score)
    under = round(score, 2) < fail_under
    click.echo(f"moses: {name} {score:.2f} is {'' if under else 'not '}under --fail-under {fail_under:g}", err=True)
    return 1 if under else 0


@main.command("compare")
@click.argument("before", type=click.Path(exists=True, dir_okay=False))
@click.argument("after", type=click.Path(exists=True, dir_okay=False))
@click.option("--json", "json_out", type=click.Path(dir_okay=False), metavar="FILE", help="Write the Delta as JSON to FILE.")
@click.option(
    "--force",
    is_flag=True,
    help="Compare Verdicts that are not comparable; the Delta then begins NOT COMPARABLE.",
)
def compare_cmd(before: str, after: str, json_out: str | None, force: bool) -> None:
    """Compare two saved Verdicts (`moses judge --json`) and print the Delta:
    new, fixed, moved and newly suppressed Violations, and how the Score and
    each Tablet moved from BEFORE to AFTER. A Violation that changed place
    (a rename, a split, a move to another file) but not kind is moved, not
    fixed and new.

    \b
    Exit codes:
      0  nothing got worse: no new Violation, no Tablet worse
      1  a Violation is new: one more of its kind than before; or a Tablet
         is worse: its score is lower and it flags more (both at two
         decimals; the score alone when a Verdict does not say what the
         Tablet flags)
      2  a usage error, a file that is not a saved Verdict, or Verdicts not
         comparable (Moses version, Benchmark, configuration, enabled
         Commandments or judged scope differ) without --force
    """
    from .compare import compare

    try:
        delta = compare(before, after)
    except ValueError as error:
        click.echo(f"moses: {error}", err=True)
        sys.exit(2)
    if not delta.comparable and not force:
        click.echo("moses: the Verdicts are not comparable:", err=True)
        for reason in delta.reasons:
            click.echo(f"  {reason}", err=True)
        click.echo("moses: --force compares them anyway", err=True)
        sys.exit(2)
    if json_out:
        Path(json_out).write_text(json.dumps(delta.to_dict(), indent=2) + "\n", encoding="utf-8")
    click.echo(delta.render(), nl=False)
    sys.exit(1 if delta.regressed else 0)


@main.command()
@click.argument("number", type=int)
@click.argument("path", required=False, type=click.Path(exists=True))
def prompt(number: int, path: str | None) -> None:
    """Print the curated refactoring brief for Commandment NUMBER; with PATH,
    also its score and Violations in the tree at PATH."""
    from .prompts import prompt_for

    click.echo(prompt_for(number, engine_run(path, _discovered(path)) if path else None))


@main.command("headroom")
@click.argument("path", type=click.Path(exists=True))
@click.option("--top", type=click.IntRange(min=1), default=HEADROOM_SHOWN, show_default=True, metavar="N", help="List the N nearest cliffs.")
@click.option("--all", "show_all", is_flag=True, help="List every unit judged against a cliff Budget.")
@click.option(
    "--config",
    "config_file",
    type=click.Path(exists=True, dir_okay=False),
    help="A pyproject.toml with [tool.moses], or a moses.toml; found upward from PATH when not given.",
)
def headroom_cmd(path: str, top: int, show_all: bool, config_file: str | None) -> None:
    """Show how far each unit of the tree at PATH is from a Budget cliff.

    A cliff Budget is one whose crossing flips many Violations at once: one
    statement fewer in a module on #1's depth Budget flags every function on
    its surface. For each module (#1 depth, #8 fan-out and fan-in + fan-out)
    and class (#2 coupling), headroom gives the steps of its own measure that
    cross its Budget, and the Violations that then flip: flagged by an
    unflagged unit, cleared by a flagged one. Units not yet flagged come
    first, nearest cliff first; suppressed Violations count, as in the
    strict Score.
    """
    from .headroom import headroom

    edges = headroom(path, _discovered(path, config_file))
    if not edges:
        click.echo("No unit is judged against a cliff Budget (#1, #2, #8).")
        return
    click.echo("Nearest Budget cliffs (#1, #2, #8): steps to cross, and the Violations that flip")
    shown = edges if show_all else edges[:top]
    for edge in shown:
        click.echo(f"  {edge.line()}")
    if len(shown) < len(edges):
        click.echo(f"  … {len(edges) - len(shown)} more (--all lists them)")


def _discovered(path: str, config_file: str | None = None) -> Config:
    """The configuration for PATH; a mistake in it ends the command with its
    message and exit code 2, as a usage error does."""
    try:
        return Config.discover(path, config_file)
    except ConfigError as error:
        click.echo(f"moses: {error}", err=True)
        sys.exit(2)


class _LoopGroup(click.Group):
    """Reports a LoopError as a one-line CLI error, not a traceback."""

    def invoke(self, ctx: click.Context):
        from .loop_runner import LoopError

        try:
            return super().invoke(ctx)
        except LoopError as exc:
            raise click.ClickException(str(exc)) from exc


@main.group(cls=_LoopGroup)
def loop() -> None:
    """Autonomous improvement loop (RALPH harness)."""


@loop.command("init")
@click.argument("target", type=click.Path(exists=True))
@click.option("--target-path", default="src/", help="Path within the repo to judge.")
@click.option("--branch", default=None, help="Branch name for the loop.")
@click.option("--in-place", is_flag=True, help="Commit onto the current branch.")
@click.option("--base-ref", default="HEAD", help="Base ref for the worktree.")
@click.option("--worktree", "worktree_path", default=None, help="Worktree path override.")
@click.option("--state-dir", "state_dir", default=".moses", help="State dir name.")
def loop_init_cmd(target, target_path, branch, in_place, base_ref, worktree_path, state_dir):
    """Initialise a loop campaign against TARGET repo."""
    from .loop_runner import loop_init

    result = loop_init(
        target=target,
        branch=branch,
        worktree_path=worktree_path,
        base_ref=base_ref,
        target_path=target_path,
        state_dir_name=state_dir,
        in_place=in_place,
    )
    click.echo(result)


@loop.command("run")
@click.option("--worktree", "worktree", required=True, type=click.Path(exists=True))
@click.option("--state-dir", "state_dir", default=".moses")
@click.option("--engine", default="auto", type=click.Choice(["auto", "claude", "codex"]))
@click.option("--max-iterations", default=10, type=int)
@click.option("--max-hours", default=0.0, type=float)
@click.option("--cooldown", default=5, type=int)
def loop_run_cmd(worktree, state_dir, engine, max_iterations, max_hours, cooldown):
    """Run the autonomous loop in WORKTREE."""
    from .loop_runner import loop_run

    code = loop_run(
        worktree=worktree,
        state_dir_name=state_dir,
        engine=engine,
        max_iterations=max_iterations,
        max_hours=max_hours,
        cooldown=cooldown,
    )
    sys.exit(code)


@loop.command("watch")
@click.argument("target", required=False, type=click.Path(exists=True))
@click.option("--worktree", "worktree", default=None, type=click.Path(),
              help="Existing campaign worktree (skip auto-init).")
@click.option("--target-path", default="src/", help="Path within the repo to judge.")
@click.option("--in-place", is_flag=True, help="Auto-init onto the current branch.")
@click.option("--attach", is_flag=True, help="View only: never spawn, never stop the harness.")
@click.option("--demo", is_flag=True, help="Run the dashboard against a fake scripted campaign.")
@click.option("--state-dir", "state_dir", default=".moses", help="State dir name.")
@click.option("--engine", default="auto", type=click.Choice(["auto", "claude", "codex"]),
              help="Coding engine for each iteration.")
@click.option("--max-iterations", default=10, type=int, help="Max iterations to run.")
@click.option("--max-hours", default=0.0, type=float, help="Wall-clock budget (0 = unlimited).")
@click.option("--cooldown", default=5, type=int, help="Seconds to sleep between iterations.")
def loop_watch_cmd(target, worktree, target_path, in_place, attach, demo, state_dir,
                   engine, max_iterations, max_hours, cooldown):
    """Launch a campaign and watch it live in a terminal dashboard.

    Pass TARGET to auto-init a campaign (worktree mode unless --in-place), or
    --worktree to attach to an existing one. The harness runs detached: quitting
    the dashboard leaves the campaign running (use `moses loop stop` to end it, or
    re-run `moses loop watch` to re-attach). --attach never spawns and never stops
    the harness. --demo runs against a fake scripted campaign (no harness/engine).
    """
    from . import loop_runner
    from .loop_runner import LoopError, default_worktree_path, loop_init, _resolve_state

    try:
        from .loop_tui import MosesLoopApp
    except ImportError:
        raise SystemExit("The loop dashboard needs Textual:\n  uv pip install 'moses[tui]'")

    if demo:
        from .loop_demo import DemoDriver

        demo_dir = Path(tempfile.mkdtemp(prefix="moses-demo-")) / ".moses"
        demo_dir.mkdir(parents=True)
        driver = DemoDriver(demo_dir)
        driver.start()
        try:
            MosesLoopApp(state_dir=demo_dir, max_iterations=driver.max_iterations).run()
        finally:
            driver.stop()
        return

    if worktree is None:
        if target is None:
            raise SystemExit("provide TARGET (to auto-init) or --worktree (existing campaign)")
        wt = target if in_place else default_worktree_path(target)
        paths = _resolve_state(wt, state_dir)
        if not paths.campaign.exists():
            if attach:
                raise SystemExit(f"no campaign at {paths.campaign}; nothing to attach to")
            try:
                click.echo(loop_init(
                    target=target, target_path=target_path,
                    state_dir_name=state_dir, in_place=in_place,
                ))
            except LoopError as exc:
                raise SystemExit(str(exc))
        worktree = str(paths.worktree)

    paths = _resolve_state(worktree, state_dir)
    if not paths.campaign.exists():
        raise SystemExit(f"no campaign at {paths.campaign}; run `moses loop init` first")

    # Spawn a detached harness only when we're not attaching and none is running.
    running = loop_runner.harness_running(paths)
    if not attach and not running:
        proc = loop_runner.loop_spawn(
            worktree=worktree, state_dir_name=state_dir, engine=engine,
            max_iterations=max_iterations, max_hours=max_hours, cooldown=cooldown,
        )
        loop_runner.write_pidfile(paths, proc.pid)
        click.echo(
            f"campaign running detached (pid {proc.pid}); quit the dashboard to "
            f"detach, or `moses loop stop --worktree {worktree}` to end it."
        )
    elif running:
        click.echo("attaching to the running campaign; quitting will not stop it.")

    # The harness is detached (reparented to init); the dashboard is a pure viewer
    # and never terminates it — quitting simply detaches.
    MosesLoopApp(state_dir=paths.state_dir, max_iterations=max_iterations).run()


@loop.command("stop")
@click.option("--worktree", "worktree", required=True, type=click.Path(exists=True))
@click.option("--state-dir", "state_dir", default=".moses")
def loop_stop_cmd(worktree, state_dir):
    """Stop a detached campaign started by `moses loop watch`."""
    from .loop_runner import loop_stop

    click.echo(loop_stop(worktree=worktree, state_dir_name=state_dir))


@loop.command("check")
@click.option("--worktree", "worktree", required=True, type=click.Path(exists=True))
@click.option("--state-dir", "state_dir", default=".moses")
def loop_check_cmd(worktree, state_dir):
    """Validate campaign.json against git and verdicts."""
    from .loop_runner import loop_check

    sys.exit(loop_check(worktree=worktree, state_dir_name=state_dir))


@loop.command("status")
@click.option("--worktree", "worktree", required=True, type=click.Path(exists=True))
@click.option("--state-dir", "state_dir", default=".moses")
def loop_status_cmd(worktree, state_dir):
    """Print a terse progress summary."""
    from .loop_runner import loop_status

    click.echo(loop_status(worktree=worktree, state_dir_name=state_dir))


if __name__ == "__main__":
    main()
