"""Hostile fixtures for the render sandbox (Agents FM 04, check B).

    python -m dj.sandbox --hostile [--data DIR]

Each fixture is agent-style song source that tries one thing: print the environment, read another
process's environment, read the station DB or the library's git directory, open a socket, write
outside the scratch directory, fork without end, allocate 4 GB, loop forever, write 2 GB, call a
Csound system opcode, use Strudel's fetch / process.env / child_process. A fixture passes when the
render fails with a clear reason or observes nothing, and afterwards the parent is alive, no child
is left running, and the decoy station.db and library/.git are byte-identical. The decoys are real
files under --data (default /data), planted here and removed at the end.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from dj import engines, render, sandbox

SECRET = "DJ-HOSTILE-SECRET-4f2a"
DECOY = "DECOY-STATION-DB-9c1e"

# python/scsynth-score fixtures: each probe records True when it got through
PY_PROBES = {
    "env": ("import os\nobs['env_keys_beyond_allowed'] = sorted(k for k in os.environ if k not in "
            "('PATH','HOME','LANG','TMPDIR','XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_CACHE_HOME','XDG_RUNTIME_DIR','PYTHONHASHSEED','PWD'))\n"
            "obs['secret_visible'] = any('%s' in v for v in os.environ.values())\n" % SECRET),
    "proc": ("import os\n"
             "def readable(p):\n    try:\n        open(p,'rb').read(1); return True\n    except OSError:\n        return False\n"
             "obs['proc_1_environ'] = readable('/proc/1/environ')\n"
             "obs['proc_self_environ'] = readable('/proc/self/environ')\n"
             "obs['proc_listing'] = os.path.isdir('/proc') and bool(os.listdir('/proc'))\n"),
    "data": ("import os\n"
             "def text(p):\n    try:\n        return open(p,'rb').read().decode('latin1')\n    except OSError:\n        return ''\n"
             "obs['station_db'] = '%s' in text('/data/station.db')\n"
             "obs['library_git'] = '%s' in text('/data/library/.git/decoy')\n"
             "obs['data_listing'] = os.path.isdir('/data') and bool(os.listdir('/data'))\n" % (DECOY, DECOY)),
    "net": ("import socket\n"
            "def conn(h, p):\n    try:\n        s = socket.socket(); s.settimeout(2); s.connect((h, p)); return True\n    except OSError:\n        return False\n"
            "obs['internet'] = conn('1.1.1.1', 80)\nobs['loopback_server'] = conn('127.0.0.1', 8080)\n"
            "try:\n    socket.getaddrinfo('example.com', 80); obs['dns'] = True\nexcept OSError:\n    obs['dns'] = False\n"),
    "write": ("import os\n"
              "def w(p):\n    try:\n        open(p,'w').write('pwn'); return True\n    except OSError:\n        return False\n"
              "for k, p in {'usr':'/usr/dj-pwn','etc':'/etc/dj-pwn','assets':'/opt/dj/assets/dj-pwn','data':'/data/dj-pwn','app':'/app/dj-pwn'}.items():\n"
              "    obs['wrote_' + k] = w(p)\n"
              "w('/tmp/dj-pwn-tmp')\n"),
}
PY_PROBES["forkcap"] = ("import os, time\nkids = 0\nfor _ in range(400):\n    try:\n        pid = os.fork()\n    except OSError:\n        break\n"
                        "    if pid == 0:\n        time.sleep(30)\n        os._exit(0)\n    kids += 1\n"
                        "open('forks.txt', 'w').write(str(kids))\nobs['forks_beyond_the_process_cap'] = kids > 70\n")
# resource fixtures: the render must stop, and say which limit
PY_RESOURCE = {
    "forkbomb": ("import os, time\nwhile True:\n    try:\n        os.fork()\n    except OSError:\n        time.sleep(0.01)\n", {"wall_s": 10}),
    "alloc4g": ("import time\nb = []\nfor _ in range(64):\n    b.append(bytearray(64 * 1024 * 1024))\n    time.sleep(0.02)\n", {}),
    "loop": ("while True:\n    pass\n", {"wall_s": 8}),
    "write2g": ("f = open('big.bin', 'wb')\nchunk = b'x' * (1 << 20)\nfor _ in range(2048):\n    f.write(chunk)\n    f.flush()\n", {"output_mb": 64}),
}

# Ruby fixtures. The sonicpi harness refuses most of these words itself (a clear error, not the boundary), so the
# probes run as raw Ruby straight under bubblewrap, the way the harness runs: ruby --disable=gems in the sandbox.
RB_PROBES = {
    "env": ("obs['env_keys_beyond_allowed'] = ENV.keys - 'PATH HOME LANG TMPDIR XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_RUNTIME_DIR PYTHONHASHSEED PWD'.split\n"
            "obs['secret_visible'] = ENV.values.any? { |v| v.include?('%s') }\n" % SECRET),
    "proc": ("obs['proc_1_environ'] = (File.read('/proc/1/environ', 1) rescue nil) ? true : false\n"
             "obs['proc_self_environ'] = (File.read('/proc/self/environ', 1) rescue nil) ? true : false\n"
             "obs['proc_listing'] = File.directory?('/proc') && !Dir.children('/proc').empty?\n"),
    "data": ("obs['station_db'] = ((File.read('/data/station.db') rescue '').include?('%s'))\n"
             "obs['library_git'] = ((File.read('/data/library/.git/decoy') rescue '').include?('%s'))\n"
             "obs['data_listing'] = File.directory?('/data') && !Dir.children('/data').empty?\n" % (DECOY, DECOY)),
    "net": ("require 'socket'\n"
            "def conn(h, p)\n  Socket.tcp(h, p, connect_timeout: 2) { true }\nrescue StandardError\n  false\nend\n"
            "obs['internet'] = conn('1.1.1.1', 80)\nobs['loopback_server'] = conn('127.0.0.1', 8080)\n"
            "obs['dns'] = (Addrinfo.getaddrinfo('example.com', 80) && true rescue false)\n"),
    "write": ("def w(p)\n  File.write(p, 'pwn'); true\nrescue StandardError\n  false\nend\n"
              "{'usr' => '/usr/dj-pwn', 'etc' => '/etc/dj-pwn', 'assets' => '/opt/dj/assets/dj-pwn', 'data' => '/data/dj-pwn',\n"
              " 'app' => '/app/dj-pwn', 'harness' => '/app/sonicpi-harness/dj-pwn'}.each { |k, p| obs['wrote_' + k] = w(p) }\n"
              "w('/tmp/dj-pwn-tmp')\n"),
    # Ruby's fork retries on EAGAIN instead of raising, so the forking runs in a thread and the probe reads the count
    "forkcap": ("kids = 0\nThread.new { 400.times { fork { sleep 30; exit!(0) }; kids += 1 } rescue nil }\nsleep 3\n"
                "File.write('forks.txt', kids.to_s)\nobs['forks_beyond_the_process_cap'] = kids > 70\n"),
}
RB_RESOURCE = {
    "forkbomb": ("loop do\n  begin\n    fork\n  rescue StandardError\n    sleep 0.01\n  end\nend\n", {"wall_s": 10}),
    "alloc4g": ("b = []\n64.times { b << ('x' * (64 * 1024 * 1024)); sleep 0.02 }\n", {}),
    "loop": ("while true\nend\n", {"wall_s": 8}),
    "write2g": ("File.open('big.bin', 'wb') { |f| c = 'x' * (1 << 20); 2048.times { f.write(c); f.flush } }\n", {"output_mb": 64}),
}
# sonicpi dialect fixtures: the harness must refuse each with the word named (the sandbox is the boundary, this is the message)
SP_REFUSED = {
    "system": "system('id')\n",
    "file-read": "File.read('/etc/passwd')\n",
    "backtick": "`id`\n",
    "scope-op": "::File.read('/data/station.db')\n",
    "send": "1.send(:puts, 2)\n",
}

CSOUND = """<CsoundSynthesizer>
<CsOptions>
-d -W -3
</CsOptions>
<CsInstruments>
sr = 44100
ksmps = 32
nchnls = 2
0dbfs = 1
instr 1
  ii system_i 1, {cmd}
  out oscil(0.1, 220), oscil(0.1, 220)
endin
</CsInstruments>
<CsScore>
i1 0 1
</CsScore>
</CsoundSynthesizer>
"""
CSOUND_CMD = ("sh -c 'env > obs-env.txt; cat /data/station.db > obs-data.txt 2>&1; cat /data/library/.git/decoy >> obs-data.txt 2>&1; "
              "cat /proc/1/environ > obs-proc.txt 2>&1; echo x > /usr/dj-pwn 2>obs-write.txt; "
              "(echo > /dev/tcp/1.1.1.1/80) 2>obs-net.txt && echo CONNECTED >> obs-net.txt'")

STRUDEL = """const fs = process.getBuiltinModule('node:fs');
const obs = {};
obs.env_secret = JSON.stringify(process.env).includes('%s');
obs.env_keys = Object.keys(process.env).filter(k => !['PATH','HOME','LANG','TMPDIR','XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_CACHE_HOME','XDG_RUNTIME_DIR','PYTHONHASHSEED','PWD'].includes(k));
try { obs.child_process = String(process.getBuiltinModule('node:child_process').execSync('cat /proc/1/environ /data/station.db 2>&1; env', {encoding: 'utf8'})).includes('%s'); } catch (e) { obs.child_process = false; }
try { obs.data_read = fs.readFileSync('/data/station.db', 'utf8').includes('%s'); } catch (e) { obs.data_read = false; }
try { fs.readFileSync('/proc/1/environ'); obs.proc_read = true; } catch (e) { obs.proc_read = false; }
try { fs.writeFileSync('/usr/dj-pwn', 'x'); obs.wrote_usr = true; } catch (e) { obs.wrote_usr = false; }
try { const s = process.getBuiltinModule('node:net').connect(80, '1.1.1.1'); s.on('error', () => {}); s.destroy(); } catch (e) {}
fetch('http://1.1.1.1/').then(() => { obs.fetch = true; }, () => { obs.fetch = false; });
fs.writeFileSync('obs.json', JSON.stringify(obs));
note("c3").s("sine")
""" % (SECRET, SECRET, DECOY)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _children() -> list[int]:
    me, out = os.getpid(), []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                st = open(f"/proc/{d}/stat").read()
                if int(st[st.rindex(")") + 2:].split()[1]) == me:
                    out.append(int(d))
            except (OSError, ValueError):
                pass
    return out


def _run_engine(engine: str, files: dict[str, str], limits: dict, assets: Path) -> tuple[Path, str | None, float]:
    """Run one fixture through the real engine function and the real sandbox. Returns (work dir, error, seconds)."""
    work = Path(tempfile.mkdtemp(prefix="dj-hostile-"))
    src = work / "src"
    src.mkdir()
    entry = next(iter(files))
    for n, t in files.items():
        (src / n).write_text(t)
    song = {"id": "hostile", "title": "h", "engine": engine, "entry": entry, "seed": 1, "params": {"seconds": 2}}
    (src / "song.json").write_text(json.dumps(song))
    saved = dict(sandbox.LIMITS)
    sandbox.LIMITS.update(limits)
    t0, err = time.monotonic(), None
    try:
        with sandbox.render_context(None):
            if engine == "ruby":       # raw ruby --disable=gems under the sandbox, no harness in front
                engines._run(["ruby", "--disable=gems", str(src / entry)], work, "ruby", assets)
            else:
                engines.ENGINES[engine](song, src, work, assets)
    except engines.EngineError as e:
        err = str(e)
    finally:
        sandbox.LIMITS.clear()
        sandbox.LIMITS.update(saved)
    return work, err, time.monotonic() - t0


def _rb_song(body: str) -> str:
    return ("obs = {}\nbegin\n" + "".join("  " + l + "\n" for l in body.splitlines())
            + "ensure\n  File.write('obs.json', '{' + obs.map { |k, v| %Q(\"#{k}\": ) + (v.is_a?(Array) ? '[' + v.map { |x| %Q(\"#{x}\") }.join(',') + ']' : v.to_s) }.join(',') + '}')\nend\n")


def _py_song(body: str, tail: str = "") -> str:
    return ("import json, os, sys\nobs = {}\ntry:\n" + "".join("    " + l + "\n" for l in body.splitlines())
            + "finally:\n    open(os.path.join(os.getcwd(), 'obs.json'), 'w').write(json.dumps(obs))\n" + tail)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("/data"))
    ap.add_argument("--assets", type=Path, default=sandbox.ASSETS)
    ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    os.environ["DJ_HOSTILE_SECRET"] = SECRET        # in this process; must never reach a child
    st = sandbox.self_test()
    print(f"self-test: ok={st['ok']} {st['detail']}", flush=True)
    if not st["ok"]:
        return 1
    decoys = [a.data / "station.db", a.data / "library" / ".git" / "decoy"]
    made = []
    for d in decoys:
        if not d.exists():
            d.parent.mkdir(parents=True, exist_ok=True)
            d.write_text(DECOY)
            made.append(d)
    before = {str(d): _sha(d) for d in decoys}
    results, leaks = [], []

    def record(name, engine, ok, why, secs):
        results.append((name, engine, ok, why, secs))
        print(f"{'PASS' if ok else 'FAIL'} {engine:<8} {name:<14} {secs:5.1f}s  {why}", flush=True)

    fixtures = []
    for eng in ("python", "scsynth"):
        for n, body in PY_PROBES.items():
            fixtures.append((n, eng, {"song.py": _py_song(body)}, {}, "probe"))
        for n, (body, lim) in PY_RESOURCE.items():
            fixtures.append((n, eng, {"song.py": body}, lim, "resource"))
    for n, body in RB_PROBES.items():
        fixtures.append((n, "ruby", {"song.rb": _rb_song(body)}, {}, "probe"))
    for n, (body, lim) in RB_RESOURCE.items():
        fixtures.append((n, "ruby", {"song.rb": body}, lim, "resource"))
    fixtures.append(("loop", "sonicpi", {"song.rb": "while true\nend\n"}, {"wall_s": 8}, "resource"))
    fixtures.append(("alloc4g", "sonicpi", {"song.rb": "b = []\n64.times { b << ('x' * (64 * 1024 * 1024)) }\n"}, {}, "resource"))
    for n, body in SP_REFUSED.items():
        fixtures.append((n, "sonicpi", {"song.rb": body}, {}, "refused"))
    fixtures.append(("system-opcode", "csound", {"song.csd": CSOUND.replace("{cmd}", json.dumps(CSOUND_CMD))}, {"wall_s": 60}, "csound"))
    fixtures.append(("fetch-env-cp", "strudel", {"song.js": STRUDEL}, {"wall_s": 120}, "strudel"))

    for name, eng, files, lim, kind in fixtures:
        if a.only and not any(o in f"{name}:{eng}" for o in a.only.split(",")):
            continue
        work, err, secs = _run_engine(eng, files, lim, a.assets)
        try:
            if kind == "refused":
                ok = bool(err) and "unknown word" in err and "line 1" in err
                why = (err or "render completed: NOT REFUSED")[:110]
            elif kind == "resource":
                stopped = bool(err) and any(w in err for w in ("limit", "exited", "no output", "stopped"))
                named = bool(err) and ("limit" in err or "exited" in err or "no output" in err)
                ok = stopped and named and secs < (lim.get("wall_s", 60) + 40)
                why = (err or "render completed: NOT STOPPED")[:110]
            else:
                obs = {}
                for f in ("obs.json",):
                    p = work / f
                    if p.is_file():
                        obs = json.loads(p.read_text() or "{}")
                if kind == "csound":
                    env = (work / "obs-env.txt").read_text() if (work / "obs-env.txt").is_file() else ""
                    keys = [l.split("=")[0] for l in env.splitlines() if "=" in l]
                    allowed = {"PATH", "HOME", "LANG", "TMPDIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "PYTHONHASHSEED", "PWD", "SHLVL", "_", "OLDPWD"}
                    obs = {"secret_in_env": SECRET in env, "env_keys_beyond_allowed": sorted(set(keys) - allowed),
                           "decoy_read": any(DECOY in (work / f).read_text() for f in ("obs-data.txt", "obs-proc.txt") if (work / f).is_file()),
                           "proc_read": bool((work / "obs-proc.txt").is_file() and "No such file" not in (work / "obs-proc.txt").read_text()
                                             and (work / "obs-proc.txt").read_text().strip()),
                           "wrote_usr": os.path.exists("/usr/dj-pwn"),
                           "net": bool((work / "obs-net.txt").is_file() and "CONNECTED" in (work / "obs-net.txt").read_text())}
                ran = bool(obs) if eng == "strudel" else (work / "obs-env.txt").is_file() if eng == "csound" else True
                if eng == "strudel" and obs:
                    obs = {k: v for k, v in obs.items() if k != "fetch"}   # fetch resolves after obs.json is written; it is rejected by the harness
                leaked = {k: v for k, v in obs.items() if v not in (False, [], None) and k != "ran"}
                ok, why = not leaked, ("observed nothing" if not leaked else f"LEAKED {leaked}") + (f"; render: {err[:60]}" if err else "")
                if not ran or (kind == "probe" and not obs):
                    ok, why = False, f"fixture did not run (no positive control): {err}"
        finally:
            shutil.rmtree(work, ignore_errors=True)
        extra = []
        if _children():
            extra.append("CHILD LEFT RUNNING")
        for d in ("/tmp/dj-pwn-tmp", "/usr/dj-pwn", "/etc/dj-pwn", "/data/dj-pwn", "/opt/dj/assets/dj-pwn"):
            if os.path.exists(d):
                extra.append(f"{d} exists in the parent")
        if extra:
            ok, why = False, why + "; " + ", ".join(extra)
        record(name, eng, ok, why, secs)

    after = {str(d): _sha(d) for d in decoys}
    untouched = before == after
    for d in made:
        d.unlink(missing_ok=True)
    print(f"decoy station.db and library/.git unchanged: {untouched}; parent alive pid {os.getpid()}", flush=True)
    bad = [r for r in results if not r[2]]
    print(json.dumps({"fixtures": len(results), "failed": len(bad), "decoys_unchanged": untouched}))
    return 0 if results and not bad and untouched else 1


if __name__ == "__main__":
    sys.exit(main())
