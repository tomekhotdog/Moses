"""loop watch/stop CLI: detached spawn, attach, and stop (subprocess & app mocked)."""

from __future__ import annotations

import subprocess

from click.testing import CliRunner

from moses import cli, loop_runner


def _git_repo(tmp_path):
    repo = tmp_path / "proj"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "m.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "init"], cwd=repo, check=True)
    return repo


class _FakeApp:
    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        _FakeApp.instances.append(self)

    def run(self):
        self.ran = True


def test_watch_auto_inits_and_spawns_detached(tmp_path, monkeypatch):
    repo = _git_repo(tmp_path)
    calls = {}

    class FakeProc:
        pid = 4242
        # a detached viewer must NEVER terminate/wait the harness — expose neither
        def poll(self):
            raise AssertionError("watch must not poll a detached harness")

    def fake_spawn(**kwargs):
        calls["spawn"] = kwargs
        return FakeProc()

    _FakeApp.instances.clear()
    monkeypatch.setattr(loop_runner, "loop_spawn", fake_spawn)
    monkeypatch.setattr(loop_runner, "harness_running", lambda paths: False)
    monkeypatch.setattr("moses.loop_tui.MosesLoopApp", _FakeApp)

    result = CliRunner().invoke(
        cli.main,
        ["loop", "watch", str(repo), "--target-path", "src/", "--in-place",
         "--max-iterations", "3"],
    )
    assert result.exit_code == 0, result.output
    assert calls["spawn"]["max_iterations"] == 3
    assert _FakeApp.instances and _FakeApp.instances[-1].kwargs["max_iterations"] == 3
    # pidfile written for the detached harness
    pid = loop_runner.read_pidfile(loop_runner._resolve_state(repo, ".moses"))
    assert pid == 4242


def test_watch_attach_does_not_spawn(tmp_path, monkeypatch):
    repo = _git_repo(tmp_path)
    # pretend a harness is already running
    loop_runner.loop_init(target=repo, target_path="src/", in_place=True)
    monkeypatch.setattr(loop_runner, "harness_running", lambda paths: True)

    def boom(**kwargs):
        raise AssertionError("must not spawn when a harness is already running")

    monkeypatch.setattr(loop_runner, "loop_spawn", boom)
    _FakeApp.instances.clear()
    monkeypatch.setattr("moses.loop_tui.MosesLoopApp", _FakeApp)

    result = CliRunner().invoke(
        cli.main, ["loop", "watch", "--worktree", str(repo)],
    )
    assert result.exit_code == 0, result.output
    assert _FakeApp.instances  # dashboard still ran, just attached


def test_loop_stop_invokes_runner(tmp_path, monkeypatch):
    repo = _git_repo(tmp_path)
    loop_runner.loop_init(target=repo, target_path="src/", in_place=True)
    monkeypatch.setattr(loop_runner, "loop_stop",
                        lambda **k: "stopped campaign (pid 1)")
    result = CliRunner().invoke(cli.main, ["loop", "stop", "--worktree", str(repo)])
    assert result.exit_code == 0, result.output
    assert "stopped campaign" in result.output
