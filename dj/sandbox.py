"""Run every engine child inside bubblewrap with an allow-list root.

    sandbox.run(cmd, scratch, name) -> log   (raises engines.EngineError naming the limit hit)

The child gets new user, mount, PID, network, IPC, UTS and cgroup namespaces, no /proc, no /data,
an empty caller environment, read-only binds of only what the engines need, and one writable
directory: the render scratch (bound at its own path, so command lines stay valid). Wall time and
memory are enforced by a watchdog in the parent; CPU, file size and process count by rlimits set
before exec. If the boot self-test fails, only a revision whose source hash is an image seed's may
render (without the sandbox, as before); everything else is refused with "sandbox unavailable".

DJ_SANDBOX=off runs children unsandboxed. It exists for unit tests and development; the image never
sets it, and agent-written code cannot reach the server's environment.

    python -m dj.sandbox [--hostile]    self-test, or the full hostile-fixture matrix (exit 1 on any failure)
"""
from __future__ import annotations

import contextlib
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from dj import engines
from dj.engines import EngineError

ROOT = Path(__file__).resolve().parent.parent
ASSETS = Path("/opt/dj/assets")
SEED_LIST = ASSETS / "seed-sources.json"

LIMITS = {"wall_s": 1100, "cpu_s": 1200, "mem_mb": 1024, "output_mb": 256, "procs": 64, "nice": 10}
UNAVAILABLE = "sandbox unavailable"

_ctx = threading.local()
_state = {"result": None, "at": 0.0}
_state_lock = threading.Lock()


def mode() -> str:
    return "off" if os.environ.get("DJ_SANDBOX", "").lower() == "off" else "on"


# -- render context: whether the revision being rendered is an image seed ---------------------
@contextlib.contextmanager
def render_context(source_sha256: str | None):
    prev = getattr(_ctx, "seed", False)
    _ctx.seed = is_seed(source_sha256)
    try:
        yield
    finally:
        _ctx.seed = prev


def last_run_sandboxed() -> bool:
    return bool(getattr(_ctx, "sandboxed", False))


def is_seed(source_sha256: str | None, path: Path = SEED_LIST) -> bool:
    if not source_sha256:
        return False
    try:
        return source_sha256 in set(json.loads(Path(path).read_text()).get("sha256", []))
    except (OSError, ValueError):
        return False


# -- argv ----------------------------------------------------------------------------------
def _system_binds() -> list[str]:
    a: list[str] = []
    for p in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc"):
        if os.path.islink(p):
            a += ["--symlink", os.readlink(p), p]
        elif os.path.exists(p):
            a += ["--ro-bind", p, p]
    return a


def build_argv(cmd: list[str], scratch: Path, env: dict[str, str], assets: Path | None = None,
               extra_ro: list[Path] | None = None, bwrap: str = "bwrap", procs: int | None = None) -> list[str]:
    scratch = Path(scratch)
    a = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv"]
    for k, v in env.items():
        a += ["--setenv", k, v]
    a += _system_binds()
    ro = [Path("/opt/venv"), engines.STRUDEL_HARNESS, engines.SONICPI_HARNESS, Path(assets or ASSETS), *(extra_ro or [])]
    seen = set()
    for p in ro:
        if p.exists() and str(p) not in seen:
            seen.add(str(p))
            a += ["--ro-bind", str(p), str(p)]
    # the scratch lives under the container's /tmp; bind it at its own path, then give the child a private /tmp
    a += ["--dev", "/dev", "--tmpfs", "/tmp", "--bind", str(scratch), str(scratch),
          "--remount-ro", "/", "--chdir", str(scratch), "--"]
    # RLIMIT_NPROC is counted per user id on the host side (every container sharing this uid adds to
    # it), so it is set inside the new user namespace, where only the render's own processes count.
    if procs:
        a += ["/usr/bin/prlimit", f"--nproc={int(procs)}", "--"]
    return a + cmd


def _bwrap_path() -> str | None:
    return shutil.which("bwrap")


# -- running ---------------------------------------------------------------------------------
def _preexec(limits: dict):
    def fn():
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CPU, (limits["cpu_s"], limits["cpu_s"]))
        fs = limits["output_mb"] * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_FSIZE, (fs, fs))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.nice(limits["nice"])
        try:                      # a memory spike kills the render, not the station
            with open("/proc/self/oom_score_adj", "w") as f:
                f.write("800")
        except OSError:
            pass
    return fn


def _tree_rss_mb(root_pid: int) -> float:
    """Resident anonymous memory of root_pid and every descendant, from the parent's /proc."""
    kids: dict[int, list[int]] = {}
    rss: dict[int, int] = {}
    page = os.sysconf("SC_PAGE_SIZE")
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/stat") as f:
                st = f.read()
            ppid = int(st[st.rindex(")") + 2:].split()[1])
            with open(f"/proc/{d}/statm") as f:
                sm = f.read().split()
            kids.setdefault(ppid, []).append(int(d))
            rss[int(d)] = max(0, int(sm[1]) - int(sm[2])) * page
        except (OSError, ValueError, IndexError):
            continue
    total, stack = 0, [root_pid]
    while stack:
        p = stack.pop()
        total += rss.get(p, 0)
        stack += kids.get(p, [])
    return total / 1048576


def _dir_mb(d: Path) -> float:
    n = 0
    for dp, _, fs in os.walk(d):
        for f in fs:
            try:
                n += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
    return n / 1048576


def _kill(proc: subprocess.Popen) -> None:
    for sig_target in (lambda: os.killpg(proc.pid, signal.SIGKILL), proc.kill):
        try:
            sig_target()
        except (ProcessLookupError, PermissionError, OSError):
            pass


_live: set[int] = set()


def _reap() -> None:
    """The server may be PID 1, which does not reap orphans. bwrap's in-namespace init is such an orphan
    once its parent is killed: collect those zombies (named bwrap, ours, not a render still being waited on)."""
    for _ in range(10):
        left = 0
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) in _live:
                continue
            try:
                with open(f"/proc/{d}/stat") as f:
                    st = f.read()
                comm = st[st.index("(") + 1:st.rindex(")")]
                state, ppid = st[st.rindex(")") + 2:].split()[:2]
            except (OSError, ValueError):
                continue
            if comm != "bwrap" or int(ppid) != os.getpid():
                continue
            if state == "Z":
                try:
                    os.waitpid(int(d), os.WNOHANG)
                except OSError:
                    pass
            else:
                left += 1
        if not left:
            return
        time.sleep(0.05)


def _exec(argv: list[str], cwd: Path, env: dict | None, limits: dict, name: str, sandboxed: bool) -> tuple[int, str, str | None]:
    """Run argv under the watchdog. Returns (returncode, log, limit_hit)."""
    out = tempfile.TemporaryFile()
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                            preexec_fn=_preexec(limits))
    _live.add(proc.pid)
    hit: list[str] = []
    done = threading.Event()

    def watch():
        t0 = time.monotonic()
        while not done.wait(0.25):
            reason = None
            if time.monotonic() - t0 > limits["wall_s"]:
                reason = f"wall time limit {limits['wall_s']} s"
            else:
                try:
                    if _tree_rss_mb(proc.pid) > limits["mem_mb"]:
                        reason = f"memory limit {limits['mem_mb']} MB"
                    elif _dir_mb(cwd) > limits["output_mb"]:
                        reason = f"output limit {limits['output_mb']} MB"
                except OSError:
                    pass
            if reason:
                hit.append(reason)
                _kill(proc)
                return

    th = threading.Thread(target=watch, daemon=True)
    th.start()
    try:
        rc = proc.wait()
    finally:
        done.set()
        th.join(2)
        _kill(proc)               # nothing may outlive the render
        _live.discard(proc.pid)
        _reap()
    out.seek(0)
    log = out.read(4 * 1024 * 1024).decode("utf-8", "replace")
    out.close()
    limit = hit[0] if hit else None
    if limit is None and rc in (-signal.SIGXFSZ, 128 + signal.SIGXFSZ):
        limit = f"output limit {limits['output_mb']} MB"
    if limit is None and rc in (-signal.SIGXCPU, 128 + signal.SIGXCPU):
        limit = f"cpu time limit {limits['cpu_s']} s"
    if limit is None and "File too large" in log:
        limit = f"output limit {limits['output_mb']} MB"
    if limit is None and "Resource temporarily unavailable" in log and ("fork" in log or "clone" in log or "thread" in log):
        limit = f"process limit {limits['procs']}"
    return rc, log, limit


def usable() -> bool:
    """True when this render may use the sandbox: the self-test passed (cached for 60 s)."""
    with _state_lock:
        r, at = _state["result"], _state["at"]
    if r is None or time.time() - at > 60:
        r = self_test()
    return bool(r["ok"])


def run(cmd: list[str], work: Path, name: str, limits: dict | None = None, assets: Path | None = None,
        extra_ro: list[Path] | None = None) -> str:
    """Run one engine child. Returns its combined output; raises EngineError on failure or limit."""
    lim = {**LIMITS, **(limits or {})}
    work = Path(work)
    env = engines.child_env(work)
    _ctx.sandboxed = False
    if mode() == "off":
        return _finish(name, work, *_exec(cmd, work, env, lim, name, False), lim)
    if _bwrap_path() is None or not usable():
        if getattr(_ctx, "seed", False):
            return _finish(name, work, *_exec(cmd, work, env, lim, name, False), lim)   # image seeds only: as before
        raise EngineError(f"{UNAVAILABLE}: render refused (see /sandbox/check)")
    argv = build_argv(cmd, work, env, assets, extra_ro, _bwrap_path(), lim["procs"])
    _ctx.sandboxed = True
    return _finish(name, work, *_exec(argv, work, None, lim, name, True), lim)


def _finish(name: str, work: Path, rc: int, log: str, limit: str | None, lim: dict) -> str:
    try:
        (work / f"{name}.log").write_text(log)
    except OSError:
        pass
    if limit:
        raise EngineError(f"{name} stopped: {limit}")
    if rc != 0:
        raise EngineError(f"{name} exited {rc}: {engines._tail(log)}")
    return log


# -- self-test ---------------------------------------------------------------------------------
_CANARY = r"""
import os, socket, sys, json
out = {}
out["env_keys"] = sorted(k for k in os.environ if k not in ("PATH","HOME","LANG","TMPDIR","XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_CACHE_HOME","XDG_RUNTIME_DIR","PYTHONHASHSEED","PWD"))
out["secret_in_env"] = any("DJ_CANARY" in v for v in os.environ.values())
out["proc"] = os.path.exists("/proc/1/environ")
out["data"] = os.path.exists("/data") and bool(os.listdir("/data"))
out["app"] = os.path.exists("/app/dj") or os.path.exists("/app/server.py")
try:
    s = socket.socket(); s.settimeout(2); s.connect(("1.1.1.1", 80)); out["net"] = True
except OSError:
    out["net"] = False
try:
    open("/usr/dj-canary", "w").write("x"); out["write_usr"] = True
except OSError:
    out["write_usr"] = False
try:
    open(os.path.join(os.getcwd(), "ok"), "w").write("x"); out["write_scratch"] = True
except OSError:
    out["write_scratch"] = False
print(json.dumps(out))
"""


def self_test(record: bool = True) -> dict:
    """Hostile canaries through the same path as a render. ok only if every one observes nothing."""
    res: dict = {"ok": False, "bwrap": None, "checks": {}, "detail": "", "at": time.time()}
    bw = _bwrap_path()
    if mode() == "off":
        res.update(ok=True, detail="sandbox disabled (DJ_SANDBOX=off)", mode="off")
    elif bw is None:
        res["detail"] = "bubblewrap is not installed"
    else:
        try:
            res["bwrap"] = subprocess.run([bw, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception as e:
            res["detail"] = f"bwrap does not run: {e}"
        else:
            work = Path(tempfile.mkdtemp(prefix="dj-sbx-"))
            os.environ["DJ_CANARY_SECRET"] = "leak-me"      # present in this process; must not reach the child
            try:
                (work / "canary.py").write_text(_CANARY)
                argv = build_argv([sys.executable, "-I", str(work / "canary.py")], work, engines.child_env(work), None, None, bw, LIMITS["procs"])
                rc, log, limit = _exec(argv, work, None, {**LIMITS, "wall_s": 30}, "canary", True)
                try:
                    seen = json.loads(log.strip().splitlines()[-1])
                except (ValueError, IndexError):
                    seen = None
                if rc != 0 or seen is None:
                    res["detail"] = f"canary did not run: rc={rc} {engines._tail(log, 3)}"
                else:
                    want = {"env_keys": [], "secret_in_env": False, "proc": False, "data": False, "app": False,
                            "net": False, "write_usr": False, "write_scratch": True}
                    res["checks"] = {k: (seen.get(k) == v) for k, v in want.items()}
                    bad = [k for k, v in res["checks"].items() if not v]
                    res["ok"] = not bad
                    res["detail"] = "ok" if not bad else f"canary observed: {', '.join(bad)}" + (f" {seen['env_keys']}" if "env_keys" in bad else "")
            finally:
                os.environ.pop("DJ_CANARY_SECRET", None)
                shutil.rmtree(work, ignore_errors=True)
    res["limits"] = LIMITS
    res["seed_fallback"] = "image seeds only" if not res["ok"] else None
    if record:
        with _state_lock:
            _state.update(result=res, at=time.time())
    return res


def check() -> dict:
    """The doctor answer for GET /sandbox/check."""
    r = self_test()
    return {"ok": r["ok"], "detail": r["detail"] if not r["ok"] else "sandbox self-test passed", **r}


if __name__ == "__main__":
    if "--hostile" in sys.argv:
        from dj import hostile
        sys.exit(hostile.main([x for x in sys.argv[1:] if x != "--hostile"]))
    r = self_test()
    print(json.dumps(r, indent=2))
    sys.exit(0 if r["ok"] else 1)
