import os
import subprocess

import pytest

from dj import mirror, stationdb
from tests.conftest import AUTHOR, PROV, git, song_json


@pytest.fixture
def mir(made, bare):
    conn = stationdb.open_db(made.data / "station.db")
    return mirror.Mirror(made, conn, str(bare), "main")


def remote_head(bare):
    return git(bare, "rev-parse", "--verify", "-q", "main", check=False).stdout.strip()


def test_disabled_without_remote_commits_locally(made):
    conn = stationdb.open_db(made.data / "station.db")
    m = mirror.Mirror(made, conn, "", "main")
    s = m.tick(force=True)
    assert s["state"] == "disabled" and s["ok"] and s["unpushed_commits"] == 1 and s["local_head"]


def test_no_secret_commits_but_does_not_push(mir, bare):
    s = mir.tick(force=True)
    assert s["state"] == "no_secret" and not s["ok"] and s["unpushed_commits"] == 1 and remote_head(bare) == ""


def test_push_then_fast_forward(mir, made, bare):
    mir.arm("tok")
    s = mir.tick(force=True)
    assert s["state"] == "ok" and s["unpushed_commits"] == 0 and remote_head(bare) == s["local_head"] and s["last_ok_at"]
    made.save_note("n1", "hello")
    s = mir.tick(force=True)
    assert s["state"] == "ok" and remote_head(bare) == s["local_head"]


def test_quiet_period_defers_commit(mir, made):
    mir.arm("tok")
    made.save_note("n1", "x")
    mir.tick()                           # written just now: not quiet yet, so nothing is committed
    assert mir.dirty()
    made.last_write -= 60
    s = mir.tick()
    assert not mir.dirty() and s["state"] == "ok"


def test_unreachable_remote_is_push_failed_and_recovers(made, tmp_path, bare):
    conn = stationdb.open_db(made.data / "station.db")
    m = mirror.Mirror(made, conn, str(tmp_path / "gone.git"), "main")
    m.arm("tok")
    s = m.tick(force=True)
    assert s["state"] == "push_failed" and s["unpushed_commits"] > 0 and not s["ok"]
    made.save_note("while-down", "still works")          # local writes continue
    assert m.tick(force=True)["unpushed_commits"] == 2
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(tmp_path / "gone.git"))     # network back
    s = m.tick()
    assert s["state"] == "ok" and s["unpushed_commits"] == 0


def test_divergence_is_reported_never_forced(mir, made, bare, tmp_path, monkeypatch):
    mir.arm("tok")
    mir.tick(force=True)
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(bare), str(other))
    (other / "foreign.txt").write_text("someone else wrote here")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "foreign")
    git(other, "push", "-q", "origin", "main")
    foreign = remote_head(bare)
    made.save_note("n2", "local only")
    argvs = []
    real = subprocess.run
    monkeypatch.setattr(mirror.subprocess, "run", lambda a, **k: (argvs.append(list(a)), real(a, **k))[1])
    s = mir.tick(force=True)
    assert s["state"] == "diverged" and not s["ok"] and s["unpushed_commits"] == 1
    assert remote_head(bare) == foreign                       # remote untouched
    made.save_note("n3", "local writes continue")
    assert mir.tick(force=True)["state"] == "diverged" and made.read_note("n3")
    pushes = [a for a in argvs if a[:2] == ["git", "push"]]
    assert pushes and all(a == ["git", "push", "origin", "main:main"] for a in pushes)
    assert not any(x in ("--force", "-f", "--force-with-lease", "--mirror") or x.startswith("+") for a in argvs for x in a)


def test_module_never_builds_a_force_push():
    import ast
    tree = ast.parse(open(mirror.__file__).read())
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert not [x for x in strings if x.startswith(("--force", "+", "--mirror", "--delete")) or x in ("-f", "rebase", "pull", "merge", "fetch")]


def test_url_with_userinfo_rejected(made):
    conn = stationdb.open_db(made.data / "station.db")
    m = mirror.Mirror(made, conn, "https://u:p@github.com/x/y.git", "main")
    m.arm("t")
    s = m.tick(force=True)
    assert s["state"] == "auth_failed" and "p@" not in s["detail"]


def test_token_only_in_per_invocation_env(monkeypatch, tmp_path):
    seen = []
    real = subprocess.run
    monkeypatch.setattr(mirror.subprocess, "run", lambda a, **k: (seen.append((list(a), dict(k["env"]))), real(a, **k))[1])
    mirror.run_git(["--version"], tmp_path, token="SECRETTOKEN", remote_url="https://github.com/x/y.git")
    argv, env = seen[0]
    assert "SECRETTOKEN" not in " ".join(argv)
    import base64
    assert base64.b64decode(env["GIT_CONFIG_VALUE_0"].split()[-1]).decode() == "x-access-token:SECRETTOKEN"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader" and env["GIT_TERMINAL_PROMPT"] == "0"
    assert "SECRETTOKEN" not in os.environ.values()
    seen.clear()
    mirror.run_git(["--version"], tmp_path, token="SECRETTOKEN", remote_url="file:///x")
    assert "GIT_CONFIG_COUNT" not in seen[0][1]


def test_token_never_in_repo_or_status(mir, made):
    mir.arm("SECRETTOKEN")
    mir.tick(force=True)
    assert "SECRETTOKEN" not in repr(mir) and "SECRETTOKEN" not in str(mir.status())
    for f in made.data.rglob("*"):
        if f.is_file() and f.stat().st_size < 5_000_000:
            assert b"SECRETTOKEN" not in f.read_bytes(), f


@pytest.mark.parametrize("err,state", [
    ("remote: Invalid username or token. Password authentication is not supported", "auth_failed"),
    ("fatal: unable to access: The requested URL returned error: 403", "auth_failed"),
    (" ! [rejected]        main -> main (fetch first)", "diverged"),
    (" ! [rejected]        main -> main (non-fast-forward)", "diverged"),
    ("fatal: Could not resolve host: github.com", "push_failed")])
def test_classifier(err, state):
    assert mirror.classify_push_failure(err) == state
