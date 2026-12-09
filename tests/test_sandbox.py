"""The sandbox contract that can be checked without bubblewrap: argv shape, limits, fail-closed, seed list.
The real isolation (hostile fixtures through bwrap) runs in the image job: python -m dj.sandbox --hostile."""
import json
import sys
import time
from pathlib import Path

import pytest

from dj import engines, library, render, sandbox


def argv(tmp_path, **kw):
    return sandbox.build_argv(["engine", "arg"], tmp_path, {"PATH": "/usr/bin", "HOME": str(tmp_path)}, procs=64, **kw)


def pairs(a):
    return [(a[i], a[i + 1]) for i in range(len(a) - 1)]


def test_argv_is_an_allow_list_with_no_proc_no_data_and_a_read_only_root(tmp_path):
    a = argv(tmp_path)
    for must in ("--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--remount-ro"):
        assert must in a
    binds = [p for flag, p in pairs(a) if flag in ("--ro-bind", "--bind")]
    assert "/proc" not in a and "/data" not in a and "/app/dj" not in a and "/app/server.py" not in a
    assert str(tmp_path) in binds and "/usr" in binds
    assert [p for f, p in pairs(a) if f == "--bind"] == [str(tmp_path)]          # the scratch is the only writable bind
    assert a.index("--remount-ro") > max(i for i, x in enumerate(a) if x in ("--ro-bind", "--bind", "--dev", "--tmpfs"))
    assert "--share-net" not in a and a[-2:] == ["engine", "arg"]
    assert ("--nproc=64" in a) and a.index("/usr/bin/prlimit") < a.index("engine")


def test_only_the_given_environment_reaches_the_child(tmp_path):
    a = argv(tmp_path)
    assert {p[0] for p in pairs(a) if p[0] == "--setenv"} == {"--setenv"}
    setenv = [(a[i + 1], a[i + 2]) for i, x in enumerate(a) if x == "--setenv"]
    assert dict(setenv) == {"PATH": "/usr/bin", "HOME": str(tmp_path)}


def test_wall_time_memory_and_output_limits_name_the_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("DJ_SANDBOX", "off")
    with pytest.raises(engines.EngineError, match="wall time limit 1 s"):
        sandbox.run([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, "t", limits={"wall_s": 1})
    with pytest.raises(engines.EngineError, match="memory limit 100 MB"):
        sandbox.run([sys.executable, "-c", "import time\nb=[]\nfor _ in range(40):\n b.append(bytearray(32<<20)); time.sleep(0.05)"],
                    tmp_path, "t", limits={"mem_mb": 100, "wall_s": 30})
    with pytest.raises(engines.EngineError, match="output limit 8 MB"):
        sandbox.run([sys.executable, "-c", "f=open('big','wb')\nfor _ in range(200):\n f.write(b'x'*(1<<20)); f.flush()"],
                    tmp_path, "t", limits={"output_mb": 8, "wall_s": 30})
    with pytest.raises(engines.EngineError, match="exited 3"):
        sandbox.run([sys.executable, "-c", "raise SystemExit(3)"], tmp_path, "t")
    assert sandbox.run([sys.executable, "-c", "print('hi')"], tmp_path, "t").strip() == "hi"


def test_a_killed_render_leaves_no_process_behind(tmp_path, monkeypatch):
    monkeypatch.setenv("DJ_SANDBOX", "off")
    code = "import os,time\nif os.fork()==0:\n time.sleep(60)\ntime.sleep(60)"
    t0 = time.time()
    with pytest.raises(engines.EngineError):
        sandbox.run([sys.executable, "-c", code], tmp_path, "t", limits={"wall_s": 1})
    assert time.time() - t0 < 10
    def alive():
        out = []
        for p in Path("/proc").iterdir():
            try:
                if p.name.isdigit() and b"time.sleep(60)" in (p / "cmdline").read_bytes():
                    out.append(p.name)
            except OSError:
                pass
        return out
    for _ in range(40):                       # SIGKILL is asynchronous
        left = alive()
        if not left:
            break
        time.sleep(0.05)
    assert not left


def fake_bwrap_missing(monkeypatch):
    monkeypatch.setenv("DJ_SANDBOX", "on")
    monkeypatch.setattr(sandbox, "_bwrap_path", lambda: None)
    monkeypatch.setitem(sandbox._state, "result", None)


def test_fail_closed_refuses_a_non_seed_render_and_names_the_reason(tmp_path, monkeypatch):
    fake_bwrap_missing(monkeypatch)
    monkeypatch.setattr(sandbox, "SEED_LIST", tmp_path / "none.json")
    with sandbox.render_context("f" * 64):
        with pytest.raises(engines.EngineError, match="sandbox unavailable"):
            sandbox.run([sys.executable, "-c", "print(1)"], tmp_path, "t")
    chk = sandbox.check()
    assert chk["ok"] is False and "bubblewrap is not installed" in chk["detail"]


def test_fail_closed_still_renders_an_image_seed(tmp_path, monkeypatch):
    fake_bwrap_missing(monkeypatch)
    seeds = tmp_path / "seed-sources.json"
    seeds.write_text(json.dumps({"sha256": ["a" * 64]}))
    monkeypatch.setattr(sandbox, "SEED_LIST", seeds)
    monkeypatch.setattr(sandbox, "is_seed", lambda sha, path=seeds: sha == "a" * 64)
    with sandbox.render_context("a" * 64):
        assert sandbox.run([sys.executable, "-c", "print('seed')"], tmp_path, "t").strip() == "seed"
        assert sandbox.last_run_sandboxed() is False
    with sandbox.render_context("b" * 64):
        with pytest.raises(engines.EngineError, match="sandbox unavailable"):
            sandbox.run([sys.executable, "-c", "print('x')"], tmp_path, "t")


def test_a_render_of_agent_code_with_no_sandbox_fails_with_the_reason_in_the_report(tmp_path, monkeypatch):
    fake_bwrap_missing(monkeypatch)
    monkeypatch.setattr(sandbox, "SEED_LIST", tmp_path / "none.json")
    d = tmp_path / "s"
    d.mkdir()
    (d / "song.json").write_text(json.dumps({"id": "s", "title": "S", "engine": "python", "entry": "song.py", "seed": 1}))
    (d / "song.py").write_text("print('hostile')")
    rep = render.render(d, tmp_path / "out", tmp_path)
    assert rep["pass"] is False and "sandbox unavailable" in rep["reason"] and not (tmp_path / "out" / "s.wav").exists()


def test_seed_list_matches_both_directory_and_library_forms(tmp_path):
    from dj import imageid
    songs = Path(__file__).resolve().parent.parent / "songs"
    sha = imageid.seed_sources(songs)
    assert len(sha) == 8                                   # 4 seeds x (committed directory, library revision)
    lst = tmp_path / "s.json"
    lst.write_text(json.dumps({"sha256": sha}))
    assert sandbox.is_seed(library.dir_source_sha256(songs / "neon-rain"), lst)
    assert not sandbox.is_seed("0" * 64, lst) and not sandbox.is_seed(None, lst)
