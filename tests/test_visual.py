"""Band mutes written into the song's source (card 4455bf3b S3): the pure transform, the two routes, and the hard rules."""
import json
import re
import subprocess
from pathlib import Path

import pytest

from dj import bands, imageid, visual, visual_api
from dj import httpapi

ROOT = Path(__file__).resolve().parent.parent
PY = '''import argparse
import numpy as np
import soundfile as sf

ap = argparse.ArgumentParser()
ap.add_argument("--out")
mix = np.zeros((100, 2), np.float32)
if mix.size:
    print("x")
sf.write(args.out, mix, 44100)
print("done")
'''
CSD = '''<CsoundSynthesizer>
<CsInstruments>
instr 1
  aL oscili 0.1, 220
  aR = aL
  outs aL, aR   ; master
endin
</CsInstruments>
<CsScore>
i1 0 5
</CsScore>
</CsoundSynthesizer>
'''
SP = '''use_bpm 96
define :lead do |n|
  play n
end
live_loop :a do
  play 60
  sleep 1
end
# a comment
live_loop :b, sync: :a do |i|
  sample :bd_haus
  sleep 1
end
'''
ALL = {"python": ("song.py", PY), "csound": ("s.csd", CSD), "sonicpi": ("song.rb", SP)}


@pytest.mark.parametrize("engine", sorted(ALL))
def test_mute_then_none_is_byte_identical_and_inspect_reads_the_code(engine):
    entry, text = ALL[engine]
    muted = visual.transform(engine, entry, text, ["bass", "air"])
    assert muted != text and visual.inspect(engine, entry, muted) == {"supported": True, "reason": None, "muted": ["bass", "air"]}
    assert visual.transform(engine, entry, muted, []) == text                              # byte for byte
    assert visual.transform(engine, entry, text, []) == text
    again = visual.transform(engine, entry, muted, ["bass", "air"])
    assert again == muted                                                                    # idempotent
    other = visual.transform(engine, entry, muted, ["sub"])
    assert visual.inspect(engine, entry, other)["muted"] == ["sub"] and "bass" not in re.sub(r"[^a-z,:-]", "", other.split("dj-band-mute:")[1].split("\n")[0])
    assert visual.transform(engine, entry, other, []) == text


@pytest.mark.parametrize("engine", sorted(ALL))
def test_crlf_text_roundtrips(engine):
    entry, text = ALL[engine]
    crlf = text.replace("\n", "\r\n")
    muted = visual.transform(engine, entry, crlf, ["mid"])
    assert "\n" not in muted.replace("\r\n", "") and visual.transform(engine, entry, muted, []) == crlf


@pytest.mark.parametrize("engine", sorted(ALL))
def test_a_hand_edited_block_is_read_back(engine):
    entry, text = ALL[engine]
    muted = visual.transform(engine, entry, text, ["bass"])
    edited = muted.replace("dj-band-mute: bass", "dj-band-mute: sub, presence")
    assert visual.inspect(engine, entry, edited)["muted"] == ["sub", "presence"]
    assert visual.transform(engine, entry, edited, []) == text                              # the marked lines go, nothing else


def test_python_block_sits_right_before_the_write_and_the_call_is_untouched():
    out = visual.transform("python", "song.py", PY, ["sub", "bass"])
    lines = out.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("sf.write("))
    assert lines[i - 1] == "# <<< dj-band-mute" and lines[i] == "sf.write(args.out, mix, 44100)"
    assert "[(0, 250)]" in out                                                              # sub and bass merge into one high-pass
    compile(out, "song.py", "exec")                                                         # still valid Python


def test_python_write_inside_an_if_is_indented_to_match():
    src = "import soundfile as sf\nx = 1\nif x:\n    sf.write('a.wav', [0.0], 8000)\n"
    out = visual.transform("python", "s.py", src, ["air"])
    assert "\n    # >>> dj-band-mute: air\n" in out and "\n    # <<< dj-band-mute\n    sf.write(" in out
    compile(out, "s.py", "exec")


@pytest.mark.parametrize("src,why", [
    ("import soundfile as sf\nprint(1)\n", "no soundfile write"),
    ("import soundfile as sf\nsf.write('a', [0], 1)\nsf.write('b', [0], 1)\n", "more than one place"),
    ("import soundfile as sf\ndef f():\n    sf.write('a', [0], 1)\nf()\n", "function or loop"),
    ("import soundfile as sf\nfor i in range(2):\n    sf.write('a', [0], 1)\n", "function or loop"),
    ("import soundfile as sf\nx = (\n", "does not parse"),
    ("from soundfile import write\nwrite('a', [0], 1)\n", "no soundfile write"),
])
def test_python_refusals(src, why):
    r = visual.inspect("python", "s.py", src)
    assert not r["supported"] and why in r["reason"]
    with pytest.raises(visual.Unsupported, match=why):
        visual.transform("python", "s.py", src, ["bass"])


@pytest.mark.parametrize("src,why", [
    ("instr 1\nendin\n", "no `outs"),
    ("instr 1\n outs aL, aR\n outs aL, aR\nendin\n", "several"),
    ("instr 1\n outs aL * 0.5, aR\nendin\n", "two plain a-rate"),
    ("instr 1\n outs kL, kR\nendin\n", "two plain a-rate"),
])
def test_csound_refusals(src, why):
    r = visual.inspect("csound", "s.csd", src)
    assert not r["supported"] and why in r["reason"]


@pytest.mark.parametrize("src,why", [
    ("play 60\nlive_loop :a do\n  sleep 1\nend\n", "outside a live_loop"),
    ("in_thread do\n  play 60\nend\nlive_loop :a do\n  sleep 1\nend\n", "outside a live_loop"),
    ("use_bpm 90\n", "no live_loop"),
    ("live_loop :a do\n  sleep 1\n  end\n", "ambiguous"),
    ("live_loop :a do\n  sleep 1\nend\nstuff\nlive_loop :b { }\n", "cannot place"),
])
def test_sonicpi_refusals(src, why):
    r = visual.inspect("sonicpi", "s.rb", src)
    assert not r["supported"] and why in r["reason"]


def test_sonicpi_is_two_added_lines_per_loop_and_nothing_re_indented():
    out = visual.transform("sonicpi", "song.rb", SP, ["bass", "presence"])
    a, b = SP.split("\n"), out.split("\n")
    assert len(b) == len(a) + 4                                                             # two loops, two lines each (however many effects they hold)
    assert [l for l in b if "dj-band-mute" not in l] == a
    assert out.count("with_fx :band_eq") == 32 and "# dj-band-mute: bass,presence" in out
    assert out.split("\n")[b.index("live_loop :a do") + 1].startswith("  with_fx")


def test_sonicpi_sub_and_air_use_hpf_and_lpf():
    out = visual.transform("sonicpi", "song.rb", SP, ["sub", "air"])
    assert "with_fx :hpf, cutoff: 34.51 do; with_fx :hpf, cutoff: 34.51 do; with_fx :lpf, cutoff: 114.23 do; with_fx :lpf, cutoff: 114.23 do" in out
    assert "end; end; end; end # dj-band-mute-end" in out


def test_unsupported_engines_have_a_one_sentence_reason():
    for e in ("scsynth", "strudel", "tool"):
        r = visual.inspect(e, "x", "anything")
        assert r["supported"] is False and r["reason"].count(".") == 1
        with pytest.raises(visual.Unsupported):
            visual.transform(e, "x", "anything", [])


def test_bad_band_names_and_muting_everything_are_refused():
    with pytest.raises(visual.Unsupported, match="unknown band"):
        visual.transform("python", "s.py", PY, ["treble"])
    with pytest.raises(visual.Unsupported, match="silence"):
        visual.transform("python", "s.py", PY, list(bands.BAND_NAMES))


def test_two_blocks_or_an_unfinished_block_are_refused():
    muted = visual.transform("python", "s.py", PY, ["bass"])
    assert "more than one" in visual.inspect("python", "s.py", muted + muted)["reason"]
    assert "no end marker" in visual.inspect("python", "s.py", muted.replace("# <<< dj-band-mute", "# x"))["reason"]


# ---- the routes ---------------------------------------------------------------------------------------------------------------

@pytest.fixture
def router():
    r = httpapi.Router()
    visual_api.register(r)
    return r


def test_routes_need_a_person_and_answer_422_with_the_reason(router):
    body = {"engine": "python", "entry": "song.py", "text": PY, "bands": ["bass"]}
    st, _ = _post(router, "/visual/transform", body, None)
    assert st == 403
    st, _ = _post(router, "/visual/transform", body, "workspace-api-key")
    assert st == 403
    st, out = _post(router, "/visual/transform", body, "7")
    assert st == 200 and out["muted"] == ["bass"] and "dj-band-mute" in out["text"]
    st, out = _post(router, "/visual/inspect", {**body, "text": out["text"]}, "7")
    assert st == 200 and out == {"supported": True, "reason": None, "muted": ["bass"]}
    st, out = _post(router, "/visual/transform", {**body, "engine": "strudel"}, "7")
    assert st == 422 and out["error"].count(".") == 1
    st, out = _post(router, "/visual/inspect", {**body, "engine": "scsynth"}, "7")
    assert st == 200 and out["supported"] is False
    st, _ = _post(router, "/visual/transform", {"engine": "python"}, "7")
    assert st == 400


def test_a_body_over_the_edit_limit_is_not_read_whole(router):
    st, _ = _post(router, "/visual/inspect", {"engine": "python", "entry": "s.py", "text": "x" * (1024 * 1024 + 10)}, "7")
    assert st == 400


def _post(router, path, body, sub):
    req = _FakeReq(path, json.dumps(body).encode(), sub)
    fn = router.find("POST", path)
    fn = fn[0] if isinstance(fn, tuple) else fn
    try:
        fn(req)
    except Exception as e:  # the real Router turns these into a 400
        return 400, {"error": str(e)}
    return req.code, req.data


class _FakeReq:
    def __init__(self, path, raw, sub):
        self.raw, self.identity, self.code, self.data, self.query, self.rest = raw, sub, None, None, {}, ""

    def length(self): return len(self.raw)
    def body(self, limit): return self.raw[:limit]
    def json(self, limit=65536): return json.loads(self.body(limit).decode()) if self.raw.strip() else {}
    def send_json(self, code, body=None, headers=None): self.code, self.data = code, body


# ---- the hard rules -----------------------------------------------------------------------------------------------------------

def test_the_new_modules_are_not_in_the_toolchain_fingerprint():
    names = {p.name for p in imageid.FILES}
    assert not names & {"visual.py", "visual_api.py", "bands.py", "editor_api.py"}


def test_the_fingerprint_input_files_are_unchanged_by_this_branch():
    def git(*a):
        try:
            return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
        except FileNotFoundError:
            pytest.skip("git is not installed")
    base = next((r for r in ("origin/master", "master") if git("rev-parse", "--verify", "-q", r).returncode == 0), None)
    if base is None or git("rev-parse", "--is-inside-work-tree").returncode:
        pytest.skip("no git history with a master ref to compare against")
    changed = set(git("diff", "--name-only", f"{base}...HEAD").stdout.split()) | set(git("diff", "--name-only", "HEAD").stdout.split())
    guarded = {"dj/dj_synth.py", "dj/engines.py", "dj/checks.py", "dj/sandbox.py", "container/install-synths.sh", "container/install-instruments.sh",
               "strudel-harness/render.mjs", "strudel-harness/package-lock.json", "sonicpi-harness/render.rb", "requirements.txt"}
    assert not changed & guarded, sorted(changed & guarded)
    # imageid.FILES names the same files by their /app path; keep this list honest against it
    in_image = {"/app/" + g for g in guarded if g.startswith(("dj/", "strudel-harness/", "sonicpi-harness/"))}
    assert {str(p) for p in imageid.FILES if str(p).startswith("/app/")} <= in_image | {"/app/strudel-harness/package-lock.json"}


def test_no_second_save_route():
    src = (ROOT / "dj" / "visual_api.py").read_text() + (ROOT / "dj" / "visual.py").read_text()
    assert not any(w in src for w in ("save_edit", "add_revision", "library_api.register", ".write_text", "open(\"", "Path("))        # text in, text out
    ui = (ROOT / "container" / "ui" / "app.js").read_text()
    save = ui[ui.index("function visSaveCode"):ui.index("function edVisualClick")]
    assert "edSave();" in save and "revisions" not in save                                                # the existing save, nothing of its own


def test_sonicpi_a_loop_without_the_mute_means_not_muted_and_the_next_transform_fixes_it():
    muted = visual.transform("sonicpi", "song.rb", SP, ["bass"])
    lines = muted.split("\n")
    i = lines.index("live_loop :b, sync: :a do |i|")
    j = next(k for k, l in enumerate(lines) if k > i and "dj-band-mute-end" in l)
    partial = "\n".join([l for k, l in enumerate(lines) if k != i + 1 and k != j])        # loop :b loses its mute lines
    assert visual.inspect("sonicpi", "song.rb", partial)["muted"] == []
    fixed = visual.transform("sonicpi", "song.rb", partial, ["bass"])
    assert visual.inspect("sonicpi", "song.rb", fixed)["muted"] == ["bass"] and fixed.count("dj-band-mute:") == 2
