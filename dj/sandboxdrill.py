"""Image-level drill for the sandboxed render path (Agents FM 04 checks A, D, E, F, G).

    python -m dj.sandboxdrill [--out DIR] [--data DIR]

Runs the real engines inside the real sandbox, real ffmpeg for the station leg, no network. Prints one
line per check and writes DIR/sandbox-drill.json. Exit 0 only when every check passes. The new songs are
reseeded variants of the committed seeds (new ids, new sources, a different render); the live DJ agent's
own songs arrive with cards 05 and 06. Needs no environment variable.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from dj import firstboot, hls, library, rendercache, renderjobs, sandbox, station, stationdb, stationset
from dj.stationset import SR

AUTHOR = {"kind": "agent", "slug": "drill", "run_id": None}
PROV = {"kind": "original", "source_url": None, "licence": "CC0-1.0", "notes": "sandbox drill"}

TOOL_V1 = '''"""Layer the cleared inputs into one 60 s piece and add a sine shimmer. A music tool: runs only inside the render sandbox."""
import argparse, json
import numpy as np, soundfile as sf
ap = argparse.ArgumentParser()
for k in ("--params", "--inputs", "--out", "--seed", "--soundfont"):
    ap.add_argument(k)
a = ap.parse_args()
p = json.load(open(a.params)); ins = json.load(open(a.inputs))
sr, n = 44100, 44100 * 60
mix = np.zeros((n, 2))
for i, path in enumerate(ins):
    x, r = sf.read(path, dtype="float64", always_2d=True)
    assert r == sr
    x = x[:n]; mix[:len(x)] += x * (p.get("gain", 0.5) / (1 + i))
t = np.arange(n) / sr
shim = 0.05 * np.sin(2 * np.pi * float(p.get("hz", 220)) * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.25 * t))
mix += shim[:, None]
sf.write(a.out, mix, sr, subtype="FLOAT")
'''
TOOL_V2 = TOOL_V1.replace("0.05 *", "0.08 *")
TOOL_CRASH = "import sys\nprint('tool crashed on purpose')\nsys.exit(3)\n"
TOOL_HOG = "import time\nb = []\nfor _ in range(64):\n    b.append(bytearray(64 * 1024 * 1024))\n    time.sleep(0.02)\n"


def _variant(src: Path, dst: Path, new_id: str, seed: int) -> None:
    shutil.copytree(src, dst)
    sj = json.loads((dst / "song.json").read_text())
    sj.update(id=new_id, title=sj["title"] + " II", seed=seed)
    (dst / "song.json").write_text(json.dumps(sj, indent=2))
    for f in dst.iterdir():                              # Csound hard-codes its seed in the orchestra
        if f.suffix == ".csd":
            f.write_text(re.sub(r"^seed \d+", f"seed {seed}", f.read_text(), flags=re.M))


def failclosed(assets: Path, songs: Path) -> int:
    """Check C: run with bubblewrap made unavailable. A non-seed render is refused, a seed render still
    works, and /sandbox/check is not ok."""
    from dj import render
    out, bad = Path(tempfile.mkdtemp(prefix="dj-fc-")), []
    chk = sandbox.check()
    print(f"{'PASS' if not chk['ok'] else 'FAIL'} C1   /sandbox/check ok={chk['ok']}: {chk['detail']}")
    bad += [] if not chk["ok"] else ["check is ok"]
    hostile = out / "hostile"
    hostile.mkdir()
    (hostile / "song.json").write_text(json.dumps({"id": "hostile", "title": "H", "engine": "python", "entry": "song.py", "seed": 1}))
    (hostile / "song.py").write_text("open('/tmp/dj-ran-unsandboxed', 'w').write('x')\n")
    rep = render.render(hostile, out / "o1", assets)
    ok = rep["pass"] is False and "sandbox unavailable" in rep["reason"] and not Path("/tmp/dj-ran-unsandboxed").exists()
    print(f"{'PASS' if ok else 'FAIL'} C2   agent code refused, never ran: {rep['reason']}")
    bad += [] if ok else ["non-seed ran"]
    seed = render.render(songs / "neon-rain", out / "o2", assets)
    ok = seed["pass"] is True and seed.get("sandboxed") is False
    print(f"{'PASS' if ok else 'FAIL'} C3   seed still renders (unsandboxed, as before): pass={seed['pass']} sandboxed={seed.get('sandboxed')}")
    bad += [] if ok else ["seed refused"]
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--failclosed", action="store_true")
    ap.add_argument("--out", type=Path, default=Path(tempfile.mkdtemp(prefix="dj-drill-out-")))
    ap.add_argument("--data", type=Path)
    ap.add_argument("--songs", type=Path, default=firstboot.DEFAULTS["songs"])
    ap.add_argument("--assets", type=Path, default=firstboot.DEFAULTS["assets"])
    a = ap.parse_args(argv)
    if a.failclosed:
        return failclosed(a.assets, a.songs)
    a.out.mkdir(parents=True, exist_ok=True)
    data = a.data or Path(tempfile.mkdtemp(prefix="dj-drill-"))
    rep: dict = {"checks": {}, "sandbox": sandbox.self_test()}
    res = rep["checks"]

    def check(name, ok, detail):
        res[name] = {"ok": bool(ok), "detail": detail}
        print(f"{'PASS' if ok else 'FAIL'} {name:<4} {detail}", flush=True)

    check("self", rep["sandbox"]["ok"], rep["sandbox"]["detail"])
    lib = stationset.prepare(data, a.songs, a.assets)         # seeds imported, rendered through the sandbox, cleared
    conn = stationdb.open_db(data / "station.db")
    rc = rendercache.RenderCache(conn, lib, assets=a.assets)

    # A: the four seeds and one new song per engine
    seeds = {sid: rc.lookup(sid, 1) for sid in lib.song_ids()}
    check("A1", all(v and v["report"]["pass"] and v["report"].get("sandboxed") for v in seeds.values()) and len(seeds) == 4,
          {k: (v["report"].get("sandboxed"), v["report"]["pass"]) for k, v in seeds.items()})
    tmp = Path(tempfile.mkdtemp(prefix="dj-variants-"))
    new = {}
    for i, sid in enumerate(sorted(lib.song_ids())):
        nid = sid + "-ii"
        _variant(a.songs / sid, tmp / nid, nid, 4040 + i)
        lib.import_seed(tmp / nid)
        lib.clear(nid, 1, "drill")
        job = None
        got = rc.get_or_render(nid, 1, requested_by="drill")
        new[nid] = got
    check("A2", all(g["path"] and g["report"].get("sandboxed") for g in new.values()) and len(new) == 4,
          {k: (g["report"]["engine"], g["report"]["pass"], g["report"].get("reason")) for k, g in new.items()})
    differ = all(new[s + "-ii"]["report"]["sha256"] != seeds[s]["report"]["sha256"] for s in seeds)
    check("A3", differ, "each new song renders to different audio than its seed")

    # E: tools
    t1 = lib.create_tool("layer", "Layer", TOOL_V1.encode(), AUTHOR)
    s1 = lib.create_tool_song({"id": "layer-one", "title": "Layer One", "seed": 1}, {"id": "layer", "revision": 1},
                              [{"song_id": "neon-rain", "revision": 1}], {"hz": 220}, AUTHOR, PROV)
    s2 = lib.create_tool_song({"id": "layer-two", "title": "Layer Two", "seed": 2}, {"id": "layer", "revision": 1},
                              [{"song_id": "glass-tide", "revision": 1}, {"song_id": "copper-wire", "revision": 1}], {"hz": 330, "gain": 0.4}, AUTHOR, PROV)
    r1, r2 = rc.get_or_render("layer-one", 1, requested_by="drill"), rc.get_or_render("layer-two", 1, requested_by="drill")
    check("E1", bool(r1["path"] and r2["path"]) and r1["report"]["sha256"] != r2["report"]["sha256"],
          {"one": (r1["report"].get("pass"), r1["report"].get("reason")), "two": (r2["report"].get("pass"), r2["report"].get("reason"))})
    t2 = lib.add_tool_revision("layer", TOOL_V2.encode(), AUTHOR, note="louder shimmer")
    still = rc.lookup("layer-one", 1)
    s3 = lib.create_tool_song({"id": "layer-three", "title": "Layer Three", "seed": 3}, {"id": "layer", "revision": 2},
                              [{"song_id": "neon-rain", "revision": 1}], {"hz": 220}, AUTHOR, PROV)
    r3 = rc.get_or_render("layer-three", 1, requested_by="drill")
    check("E2", t2["revision"] == 2 and bool(still and still["hit"]) and bool(r3["path"]) and r3["report"]["sha256"] != r1["report"]["sha256"],
          {"new_tool_revision": t2["revision"], "old_song_cache_still_valid": bool(still), "new_song_renders": bool(r3["path"])})
    lib.create_song({"id": "loose", "title": "Loose", "engine": "python", "entry": "song.py", "seed": 1}, {"song.py": b"print(1)"}, AUTHOR, PROV)
    try:
        lib.create_tool_song({"id": "layer-bad", "title": "Bad", "seed": 4}, {"id": "layer", "revision": 1}, [{"song_id": "loose", "revision": 1}], {}, AUTHOR, PROV)
        check("E3", False, "an uncleared input was accepted")
    except library.LibraryError as e:
        check("E3", "not cleared" in str(e), str(e))

    # D: jobs run one after the other; failures keep reason and limit; restart does not leave running
    lib.create_tool("crash", "Crash", TOOL_CRASH.encode(), AUTHOR)
    lib.create_tool("hog", "Hog", TOOL_HOG.encode(), AUTHOR)
    for sid, tid in (("crash-song", "crash"), ("hog-song", "hog")):
        lib.create_tool_song({"id": sid, "title": sid, "seed": 5}, {"id": tid, "revision": 1}, [], {}, AUTHOR, PROV)
        lib.clear(sid, 1, "drill")
    lib.create_tool_song({"id": "layer-four", "title": "Layer Four", "seed": 6}, {"id": "layer", "revision": 1},
                         [{"song_id": "copper-wire", "revision": 1}], {"hz": 440}, AUTHOR, PROV)
    jobs = renderjobs.RenderJobs(lib, data / "station.db", assets=a.assets)
    conn.execute("INSERT INTO render_jobs(song_id,revision,requested_by,state,created_at,started_at) VALUES ('x',1,'drill','running',?,?)", (time.time(), time.time()))
    recovered = jobs.recover()
    ids = [jobs.submit(s, 1, "drill")["id"] for s in ("layer-four", "crash-song", "hog-song")]
    jobs.start()
    done = [jobs.wait(i, 600) for i in ids]
    jobs.stop()
    seq = all(done[i]["finished_at"] <= done[i + 1]["started_at"] + 0.01 for i in range(len(done) - 1))
    check("D1", seq and done[0]["state"] == "done", [(j["song_id"], j["state"], round(j["wall_time_s"] or 0, 1)) for j in done])
    check("D2", done[1]["state"] == "failed" and "exited 3" in (done[1]["reason"] or "") and done[2]["state"] == "failed"
          and "memory limit" in (done[2]["limit_hit"] or ""), {"crash": done[1]["reason"], "hog": (done[2]["reason"], done[2]["limit_hit"])})
    left = conn.execute("SELECT COUNT(*) FROM render_jobs WHERE state='running'").fetchone()[0]
    check("D3", recovered == 1 and left == 0, f"a job left running by a dead process was marked failed ({recovered}); still running: {left}")

    # F: a queued song whose render fails never airs; cleared rotation keeps playing through the real mixer and ffmpeg
    st_conn = stationdb.open_db(data / "station.db")
    st_rc = rendercache.RenderCache(st_conn, lib, assets=a.assets)
    sink = hls.Hls(a.out / "hls", live=False)
    st = station.Station(lib, st_conn, sink, rc=st_rc, free_pcm=False)
    st.limit = 3
    qid = st.enqueue("crash-song", None, "end", 4, "user:drill")["id"]
    now, failed_seen = 0.0, False
    while True:
        now += 1.0
        st.step(now)
        if not failed_seen and ("crash-song", 1) in st._rendering:
            key = st._renders.get_nowait()
            st.process_render(stationdb.open_db(st._db_path), st_rc, key)
            failed_seen = True
        if st._eid >= 3 and st.mixer.remaining_s() <= 0:
            break
        if not st.pump(SR) or now > 3600:
            break
    sink.finish()
    item = next(q for q in st.snapshot()["queue"] if q["id"] == qid)
    aired = [e["song_id"] for e in st.entries]
    check("F", failed_seen and item["state"] == "failed" and "crash-song" not in aired and len(aired) >= 3 and sink.alive() is not None,
          {"queue_item": (item["state"], item["reason"]), "aired": aired})

    # G: the capped cache and the render evidence
    rec = lib.renders("layer-one", 1).get(rc.fingerprint) or {}
    check("G", bool(rec.get("sandboxed")) and rec.get("requested_by") == "drill" and rec.get("toolchain_fingerprint") == rc.fingerprint
          and rc.total_bytes() <= rc.max_bytes and rc.total_bytes() > 0,
          {"record": {k: rec.get(k) for k in ("sandboxed", "requested_by", "toolchain_fingerprint", "wall_time_s")}, "cache_bytes": rc.total_bytes(), "cap_bytes": rc.max_bytes})

    rep["ok"] = all(v["ok"] for v in res.values())
    (a.out / "sandbox-drill.json").write_text(json.dumps(rep, indent=2, default=str) + "\n")
    print(json.dumps({"ok": rep["ok"], "checks": {k: v["ok"] for k, v in res.items()}}))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
