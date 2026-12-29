"""git_status_cached: the TTL cache + single-flight behind /api/git-info.

/api/git-info is asked for on every session switch and one git_status() call
spawns up to eight git subprocesses (0.5-1 s on a loaded box). The cached
wrapper serves a snapshot younger than the TTL, makes concurrent callers share
one computation, and is cleared by any mutating git command that runs through
_run_git.
"""
import subprocess
import threading
import time

from api import workspace_git


def _fake_status(ws, calls):
    calls.append(str(ws))
    return {
        "is_git": True,
        "branch": "main",
        "ahead": 0,
        "behind": 0,
        "totals": {"changed": 0, "staged": 0, "unstaged": 0, "untracked": 0},
        "files": [],
        "truncated": False,
    }


def test_second_call_is_served_from_the_cache(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(workspace_git, "git_status", lambda ws: _fake_status(ws, calls))
    workspace_git.invalidate_git_info_cache()

    first = workspace_git.git_status_cached(tmp_path)
    second = workspace_git.git_status_cached(tmp_path)
    assert len(calls) == 1, "a second read inside the TTL recomputed git status"
    assert first == second
    assert first is not second, "the cache handed out the stored object itself"


def test_returned_snapshot_cannot_poison_the_cache(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(workspace_git, "git_status", lambda ws: _fake_status(ws, calls))
    workspace_git.invalidate_git_info_cache()

    first = workspace_git.git_status_cached(tmp_path)
    first["branch"] = "mutated"
    second = workspace_git.git_status_cached(tmp_path)
    assert second["branch"] == "main"


def test_ttl_expiry_recomputes(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(workspace_git, "git_status", lambda ws: _fake_status(ws, calls))
    workspace_git.invalidate_git_info_cache()

    workspace_git.git_status_cached(tmp_path, ttl=0.01)
    time.sleep(0.05)
    workspace_git.git_status_cached(tmp_path, ttl=0.01)
    assert len(calls) == 2


def test_concurrent_callers_share_one_computation(monkeypatch, tmp_path):
    calls = []
    calls_lock = threading.Lock()

    def slow_status(ws):
        with calls_lock:
            calls.append(str(ws))
        time.sleep(0.15)
        return _fake_status(ws, [])

    monkeypatch.setattr(workspace_git, "git_status", slow_status)
    workspace_git.invalidate_git_info_cache()

    results = []
    errors = []

    def worker():
        try:
            results.append(workspace_git.git_status_cached(tmp_path))
        except Exception as exc:  # pragma: no cover - diagnostic
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    # Let the first caller enter the computation before the rest arrive.
    time.sleep(0.03)
    for t in threads:
        t.join(timeout=5)

    assert not errors
    assert len(results) == 4
    assert len(calls) == 1, f"concurrent callers ran git_status {len(calls)} times"
    assert all(r == results[0] for r in results)


def test_mutating_git_command_invalidates_and_read_only_does_not(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(workspace_git, "git_status", lambda ws: _fake_status(ws, calls))
    workspace_git.invalidate_git_info_cache()

    workspace_git.git_status_cached(tmp_path)
    assert len(calls) == 1

    workspace_git._invalidate_after_git_command(["status", "--porcelain"])
    workspace_git._invalidate_after_git_command(["diff", "--numstat"])
    workspace_git.git_status_cached(tmp_path)
    assert len(calls) == 1, "a read-only git command invalidated the cache"

    workspace_git._invalidate_after_git_command(["commit", "-m", "x"])
    workspace_git.git_status_cached(tmp_path)
    assert len(calls) == 2, "a mutating git command left the cache stale"


def test_unknown_git_command_invalidates(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(workspace_git, "git_status", lambda ws: _fake_status(ws, calls))
    workspace_git.invalidate_git_info_cache()

    workspace_git.git_status_cached(tmp_path)
    workspace_git._invalidate_after_git_command(["some-future-subcommand"])
    workspace_git.git_status_cached(tmp_path)
    assert len(calls) == 2


def test_write_during_computation_is_not_overwritten_by_the_older_snapshot(monkeypatch, tmp_path):
    calls = []

    def status_that_sees_a_write(ws):
        calls.append(str(ws))
        # A write lands while this snapshot is being computed.
        workspace_git.invalidate_git_info_cache()
        return _fake_status(ws, [])

    monkeypatch.setattr(workspace_git, "git_status", status_that_sees_a_write)
    workspace_git.invalidate_git_info_cache()

    workspace_git.git_status_cached(tmp_path)
    workspace_git.git_status_cached(tmp_path)
    assert len(calls) == 2, "a snapshot that predates a write was cached"


def _git(cwd, *args):
    result = subprocess.run(
        ["git", *args], cwd=str(cwd), shell=False, text=True,
        capture_output=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    return result.stdout


def test_real_repo_mutation_clears_the_cached_snapshot(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "a.txt").write_text("one\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "init")

    workspace_git.invalidate_git_info_cache()
    clean = workspace_git.git_status_cached(repo)
    assert clean["is_git"] is True

    # A real write through the module (git add) must drop the snapshot, so the
    # next read is not the pre-write state for the rest of the TTL.
    (repo / "b.txt").write_text("two\n", encoding="utf-8")
    workspace_git.git_stage(repo, ["b.txt"])
    after = workspace_git.git_status_cached(repo)
    assert after["totals"]["staged"] == 1
