"""loop_spawn: start the RALPH harness as a supervised background process."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from moses import loop_runner
from moses.loop_runner import default_worktree_path, loop_init, loop_spawn


@pytest.fixture
def inited_repo(tmp_path):
    repo = tmp_path / "proj"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "m.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "init"], cwd=repo, check=True)
    loop_init(target=repo, target_path="src/", in_place=True)
    return repo


def test_default_worktree_path():
    p = default_worktree_path("/a/b/proj")
    assert p.name == "proj-moses-loop" and p.parent == Path("/a/b")


def test_loop_spawn_builds_env_and_is_nonblocking(inited_repo, monkeypatch):
    captured = {}

    class FakePopen:
        def __init__(self, args, cwd=None, env=None, stdin=None, stdout=None,
                     stderr=None, start_new_session=False):
            captured["args"] = args
            captured["env"] = env
            captured["stdin"] = stdin
            captured["stdout"] = stdout
            captured["stderr"] = stderr
            self.returncode = None

        def poll(self):
            return None

    monkeypatch.setattr(loop_runner.subprocess, "Popen", FakePopen)
    proc = loop_spawn(worktree=inited_repo, state_dir_name=".moses",
                      engine="claude", max_iterations=7, cooldown=1)
    assert proc.poll() is None  # non-blocking: returns immediately
    assert captured["args"][0] == "bash"
    assert captured["env"]["MOSES_MAX_ITERATIONS"] == "7"
    assert captured["env"]["MOSES_ENGINE"] == "claude"
    assert "MOSES_PYTHON" in captured["env"]
    # the harness must not share the terminal with the dashboard
    assert captured["stdin"] == subprocess.DEVNULL
    assert captured["stdout"] == subprocess.DEVNULL
    assert captured["stderr"] == subprocess.DEVNULL


def test_harness_path_keeps_the_callers_tools_first(inited_repo, monkeypatch):
    # The coding engine runs the target project's own `python` and `pytest`.
    # Moses' environment may only fill in a missing `moses`, never shadow them.
    captured = {}

    class FakePopen:
        def __init__(self, args, env=None, **kwargs):
            captured["env"] = env

    monkeypatch.setattr(loop_runner.subprocess, "Popen", FakePopen)
    monkeypatch.setenv("PATH", os.pathsep.join(["/project/venv/bin", "/usr/bin"]))
    loop_spawn(worktree=inited_repo, state_dir_name=".moses", engine="claude")
    assert captured["env"]["PATH"].split(os.pathsep) == [
        "/project/venv/bin",
        "/usr/bin",
        str(Path(sys.executable).parent),
    ]


def test_loop_spawn_is_detached(inited_repo, monkeypatch):
    captured = {}

    class FakePopen:
        def __init__(self, args, cwd=None, env=None, stdin=None, stdout=None,
                     stderr=None, start_new_session=False):
            captured["start_new_session"] = start_new_session

        def poll(self):
            return None

    monkeypatch.setattr(loop_runner.subprocess, "Popen", FakePopen)
    loop_spawn(worktree=inited_repo, state_dir_name=".moses", engine="none")
    assert captured["start_new_session"] is True  # survives the dashboard exiting


def test_pidfile_roundtrip_and_harness_running(inited_repo):
    import os
    from moses.loop_runner import (
        _resolve_state, harness_running, read_pidfile, write_pidfile,
    )
    paths = _resolve_state(inited_repo, ".moses")
    assert harness_running(paths) is False  # no pidfile yet
    write_pidfile(paths, os.getpid())       # our own live pid
    assert read_pidfile(paths) == os.getpid()
    assert harness_running(paths) is True
    # a pid that is (almost certainly) not alive
    write_pidfile(paths, 999999)
    assert harness_running(paths) is False


def test_loop_stop_without_pidfile(inited_repo):
    from moses.loop_runner import loop_stop
    assert loop_stop(worktree=inited_repo, state_dir_name=".moses") == "no running campaign"


def _detached_sleeper(ignore_sigterm: bool) -> int:
    """Start a ``sleep`` that leads its own process group and is not our
    child (as a detached harness is not the dashboard's), and return its pid."""
    launcher = (
        "import signal, subprocess\n"
        + ("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" if ignore_sigterm else "")
        + "print(subprocess.Popen(['sleep', '60'], start_new_session=True,"
        + " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid)\n"
    )
    out = subprocess.run([sys.executable, "-c", launcher], check=True, capture_output=True, text=True)
    return int(out.stdout)


def _gone(pid: int) -> bool:
    import time
    from moses.loop_runner import _pid_alive

    deadline = time.monotonic() + 5
    while _pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not _pid_alive(pid)


@pytest.mark.parametrize("ignore_sigterm", [False, True], ids=["terminates", "killed-after-grace"])
def test_loop_stop_ends_a_running_harness_and_clears_its_pidfile(inited_repo, ignore_sigterm):
    from moses.loop_runner import _resolve_state, loop_stop, read_pidfile, write_pidfile

    paths = _resolve_state(inited_repo, ".moses")
    pid = _detached_sleeper(ignore_sigterm)
    write_pidfile(paths, pid)
    assert loop_stop(worktree=inited_repo, state_dir_name=".moses") == f"stopped campaign (pid {pid})"
    assert _gone(pid)
    assert read_pidfile(paths) is None
    assert not (paths.state_dir / "harness.pid").exists()


def test_loop_stop_clears_a_stale_pidfile(inited_repo):
    from moses.loop_runner import _resolve_state, loop_stop, write_pidfile

    paths = _resolve_state(inited_repo, ".moses")
    write_pidfile(paths, 999999)
    assert loop_stop(worktree=inited_repo, state_dir_name=".moses") == "no running campaign"
    assert not (paths.state_dir / "harness.pid").exists()
