"""Band mutes written into a song's own source (card 4455bf3b, slice S3): pure text in, text out. No library, no jobs, no disk, and
nothing here ever runs the song code (Python is only parsed).

A mute is ONE marker-delimited block per engine, engine-native, so a saved revision renders with it and the code is the state:
inspect() reads the muted set back from the markers, transform() rewrites that one block, and with no band muted the block is
removed and the text is byte-identical to what it was before the first mute.

    python   a block just before the single top-level sf.write(...): it wraps sf.write so the data argument is filtered first
             (scipy Butterworth, zero phase, float32, one channel at a time)
    csound   a block just before the single `outs aL, aR`: clfilt (Butterworth, 8 poles) band-passes of what stays, summed back into those two variables
    sonicpi  inside every top-level live_loop, ONE with_fx line after the `do` and one `end` line before the loop's `end`
    others   scsynth, strudel and tool songs are refused with a reason (REASONS)
"""
from __future__ import annotations

import ast
import math
import re

from dj import bands as bandmod

MARK = "dj-band-mute"
EDGES = {n: (lo, hi) for n, lo, hi in bandmod.BANDS}
SUPPORTED = ("python", "csound", "sonicpi")
REASONS = {
    "scsynth": "A scsynth song builds an OSC score with no single master output in its text that a mute can safely wrap.",
    "strudel": "A Strudel song renders through a web-audio graph that has no single final output the editor can filter.",
    "tool": "A tool song's sound comes from a stored music tool, not from text in this revision.",
}
CSOUND_POLES = 24                     # clfilt poles per edge of a band that stays
CSOUND_PAD = 1.08                     # the corner of a band that stays moves this factor into the muted band (1 = on the band edge)
PY_ORDER = 8                          # per-direction order; sosfiltfilt runs it forwards and backwards
SONICPI_DB = -40                      # band_eq notch depth at its centre
SONICPI_RES = 0.7                     # band_eq rq of each notch: 0.6 cuts the neighbouring band a lot, 1.0 and above is unstable in the pinned Sonic Pi
SONICPI_EQ_OCTAVES = 0.2             # one notch per started 0.2 octave of a muted middle band
SONICPI_PASS_STAGES = 2               # fx hpf / lpf are 2nd order (12 dB/oct): two in a row to put a tone an octave away 18 dB down
SONICPI_ENABLED = True


class Unsupported(ValueError):
    """The text cannot take a band mute; str(e) is one sentence the editor shows."""


def _names(bands) -> list[str]:
    if isinstance(bands, (str, bytes)) or not hasattr(bands, "__iter__"):
        raise Unsupported("bands must be a list of band names")
    bad = [b for b in bands if b not in EDGES]
    if bad:
        raise Unsupported(f"unknown band {bad[0]!r}: the bands are {', '.join(bandmod.BAND_NAMES)}")
    return [n for n in bandmod.BAND_NAMES if n in set(bands)]


def _ranges(names: list[str]) -> list[tuple[int, int | None]]:
    """Muted bands as merged (low, high) Hz ranges; low 0 means 'everything below high', high None 'everything above low'."""
    out: list[list] = []
    for n in names:
        lo, hi = EDGES[n]
        if out and out[-1][1] == lo:
            out[-1][1] = hi
        else:
            out.append([lo, hi])
    return [(a, b) for a, b in out]


def _nl(text: str) -> str:
    return "\r" if "\r\n" in text else ""


# ---- block markers -------------------------------------------------------------------------------------------------------------

def _block_re(cc: str):
    return (re.compile(r"^\s*" + re.escape(cc) + r" >>> " + MARK + r": ?(.*?)\s*$"),
            re.compile(r"^\s*" + re.escape(cc) + r" <<< " + MARK + r"\s*$"))


def _parse_names(raw: str) -> list[str]:
    return [n for n in bandmod.BAND_NAMES if n in {p.strip() for p in raw.split(",")}]


def _strip_block(lines: list[str], cc: str) -> tuple[list[str], list[str]]:
    """(lines without the block, muted names from its header). Raises Unsupported for an unfinished or doubled block."""
    begin, end = _block_re(cc)
    starts = [i for i, l in enumerate(lines) if begin.match(l.rstrip("\r"))]
    if not starts:
        if any(end.match(l.rstrip("\r")) for l in lines):
            raise Unsupported(f"the {MARK} block has an end marker but no start marker: fix or delete it")
        return lines, []
    if len(starts) > 1:
        raise Unsupported(f"there is more than one {MARK} block: delete all but one")
    i = starts[0]
    j = next((k for k in range(i + 1, len(lines)) if end.match(lines[k].rstrip("\r"))), None)
    if j is None:
        raise Unsupported(f"the {MARK} block has no end marker: fix or delete it")
    return lines[:i] + lines[j + 1:], _parse_names(begin.match(lines[i].rstrip("\r")).group(1))


def _header(cc: str, names: list[str], ind: str, cr: str) -> str:
    return f"{ind}{cc} >>> {MARK}: {','.join(names)}{cr}"


def _footer(cc: str, ind: str, cr: str) -> str:
    return f"{ind}{cc} <<< {MARK}{cr}"


# ---- python --------------------------------------------------------------------------------------------------------------------

_LOOPS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp,
          ast.DictComp, ast.GeneratorExp)


def _py_site(base: str) -> tuple[int, str]:
    """(0-based line to insert before, indent, soundfile name) of the single top-level sf.write call; raises Unsupported."""
    try:
        tree = ast.parse(base)
    except (SyntaxError, ValueError) as e:
        raise Unsupported("The Python source does not parse, so the mute cannot be placed.") from e
    sf_names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            sf_names.update(a.asname or a.name for a in n.names if a.name == "soundfile")
    calls = []
    parents: dict[int, ast.AST] = {}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p):
            parents[id(c)] = p
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "write"
                and isinstance(n.func.value, ast.Name) and n.func.value.id in sf_names):
            calls.append(n)
    if not calls:
        raise Unsupported("The Python source has no soundfile write call (sf.write(...)) to filter in front of.")
    if len(calls) > 1:
        raise Unsupported("The Python source writes audio in more than one place (several sf.write calls).")
    call, node = calls[0], calls[0]
    stmt = None
    while id(node) in parents:
        node = parents[id(node)]
        if isinstance(node, _LOOPS):
            raise Unsupported("The sf.write call sits inside a function or loop, so one filter in front of it is not enough.")
        if stmt is None and isinstance(node, ast.stmt):
            stmt = node
    if stmt is None:
        raise Unsupported("The sf.write call is not a plain statement.")
    line = base.split("\n")[stmt.lineno - 1]
    if line[:stmt.col_offset].strip():
        raise Unsupported("The sf.write call shares its line with other statements.")
    return stmt.lineno - 1, line[:stmt.col_offset], call.func.value.id


def _py_block(names: list[str], ind: str, sfname: str) -> list[str]:
    rng = repr(_ranges(names))
    body = [
        "import numpy as _dj_np, scipy.signal as _dj_sg",
        f"_DJ_MUTED = {rng}   # (low Hz, high Hz); low 0 = everything below, high None = everything above",
        "def _dj_mute(_d, _sr, _order=%d):" % PY_ORDER,
        "    _a = _dj_np.asarray(_d); _one = _a.ndim == 1",
        "    if _one: _a = _a[:, None]",
        "    _out = _dj_np.empty(_a.shape, _dj_np.float32); _nyq = _sr / 2 * 0.99",
        "    _sos = []",
        "    for _lo, _hi in _DJ_MUTED:",
        "        if _lo == 0: _sos.append(_dj_sg.butter(_order, min(_hi, _nyq), 'highpass', fs=_sr, output='sos'))",
        "        elif _hi is None or _hi >= _nyq: _sos.append(_dj_sg.butter(_order, _lo, 'lowpass', fs=_sr, output='sos'))",
        "        else: _sos.append(_dj_sg.butter(_order // 2, [_lo, _hi], 'bandstop', fs=_sr, output='sos'))",
        "    for _c in range(_a.shape[1]):                      # one channel at a time, float32: a long stereo song stays small",
        "        _x = _a[:, _c].astype(_dj_np.float32)",
        "        for _s in _sos: _x = _dj_sg.sosfiltfilt(_s, _x).astype(_dj_np.float32)",
        "        _out[:, _c] = _x",
        "    if _a.dtype.kind in 'iu':                          # integer PCM in, integer PCM out",
        "        _i = _dj_np.iinfo(_a.dtype); _out = _dj_np.clip(_dj_np.rint(_out), _i.min, _i.max).astype(_a.dtype)",
        "    return _out[:, 0] if _one else _out",
        f"_dj_write = {sfname}.write",
        "def _dj_filtered_write(file, data, samplerate, *args, **kwargs):",
        "    return _dj_write(file, _dj_mute(data, samplerate), samplerate, *args, **kwargs)",
        f"{sfname}.write = _dj_filtered_write",
    ]
    return [ind + l for l in body]


# ---- csound --------------------------------------------------------------------------------------------------------------------

_OUTS = re.compile(r"^\s*outs\s+(g?a\w*)\s*,\s*(g?a\w*)\s*(?:;.*)?$")


def _cs_site(base_lines: list[str]) -> tuple[int, str, str, str]:
    idx = [i for i, l in enumerate(base_lines) if re.match(r"^\s*outs[\s,]", l.split(";")[0] + " ")]
    if not idx:
        raise Unsupported("The Csound source has no `outs aL, aR` line to filter in front of.")
    if len(idx) > 1:
        raise Unsupported("The Csound source has several `outs` lines (more than one output point).")
    m = _OUTS.match(base_lines[idx[0]].rstrip("\r"))
    if not m:
        raise Unsupported("The Csound `outs` line does not take two plain a-rate variables, so the mute cannot be placed.")
    l = base_lines[idx[0]]
    return idx[0], l[:len(l) - len(l.lstrip())], m.group(1), m.group(2)


def _passbands(names: list[str]) -> list[tuple[int, int | None]]:
    """The bands that stay: the gaps between the muted ranges, as (low, high) with 0 = no low edge and None = no high edge."""
    out, at = [], 0
    for lo, hi in _ranges(names):
        if lo > at:
            out.append((at, lo))
        at = hi if hi is not None else -1
    if at != -1:
        out.append((at, None))
    return out


def _fc(hz: float):
    return int(hz) if float(hz).is_integer() else round(hz, 1)


def _cs_block(names: list[str], ind: str, left: str, right: str) -> list[str]:
    """What stays is summed from steep band-passes (clfilt: Butterworth, CSOUND_POLES poles, so the neighbouring bands keep their
    level); a cascade of the 2-pole butterbr / butterhp / butterlp droops in the pass bands by several dB."""
    keep, out = _passbands(names), []
    for v in (left, right):
        tmp = [f"aDJ{v.lstrip('g')}{k}" for k in range(len(keep))]
        for t, (lo, hi) in zip(tmp, keep):
            src = v
            if lo:
                out.append(f"{t} clfilt {src}, {_fc(lo * CSOUND_PAD)}, 1, {CSOUND_POLES}")
                src = t
            if hi is not None:
                out.append(f"{t} clfilt {src}, {_fc(hi / CSOUND_PAD)}, 0, {CSOUND_POLES}")
        out.append(f"{v} = " + " + ".join(tmp))
    return [ind + l for l in out]


# ---- sonic pi ------------------------------------------------------------------------------------------------------------------

_SP_OPEN = re.compile(r"#\s*" + MARK + r": ?(.*?)\s*$")
_SP_CLOSE = re.compile(r"#\s*" + MARK + r"-end\s*$")
_LOOP = re.compile(r"^live_loop\s+:\w+.*\bdo(\s*\|[^|]*\|)?\s*(#.*)?$")
_SOUND = re.compile(r"^(play|play_chord|play_pattern|play_pattern_timed|sample|synth|in_thread|at|time_warp|with_fx|loop|density|sync|cue)\b")


def _midi(hz: float) -> float:
    return round(69 + 12 * math.log2(hz / 440.0), 2)


def _sp_strip(lines: list[str]) -> tuple[list[str], list[list[str]]]:
    keep, sets = [], []
    for l in lines:
        s = l.rstrip("\r")
        m = _SP_OPEN.search(s)
        if m and s.lstrip().startswith("with_fx"):
            sets.append(_parse_names(m.group(1)))
        elif _SP_CLOSE.search(s) and s.lstrip().startswith("end"):
            pass
        else:
            keep.append(l)
            continue
    return keep, sets


def _sp_loops(base: list[str]) -> list[tuple[int, int]]:
    """(line of each top-level live_loop's `do`, line of its `end`); raises Unsupported when sound could be made outside one."""
    loops, i, n = [], 0, len(base)
    while i < n:
        s = base[i].rstrip("\r")
        if not s.strip() or s[0] in " \t" or s.lstrip().startswith("#"):
            i += 1
            continue
        if s.startswith("live_loop"):
            if not _LOOP.match(s):
                raise Unsupported("A live_loop is written in a form the editor cannot place the mute in (it must end its first line with `do`).")
            j = i + 1
            while j < n and (not base[j].strip() or base[j][0] in " \t" or base[j].lstrip().startswith("#")):
                j += 1
            if j >= n or not re.match(r"^end\b", base[j]):
                raise Unsupported("The extent of a live_loop is ambiguous (its closing `end` is not at the left margin).")
            loops.append((i, j))
            i = j + 1
            continue
        if re.match(r"^(define|def)\b", s):                      # a definition runs only when a live_loop calls it
            j = i + 1
            while j < n and not re.match(r"^end\b", base[j]):
                j += 1
            if j >= n:
                raise Unsupported("The extent of a definition is ambiguous (no closing `end` at the left margin).")
            i = j + 1
            continue
        if _SOUND.match(s) or re.search(r"\bdo(\s*\|[^|]*\|)?\s*$", s):
            raise Unsupported("This song makes sound outside a live_loop (top-level play, sample, in_thread or another block), so a mute inside the loops would miss it.")
        i += 1
    if not loops:
        raise Unsupported("The Sonic Pi source has no live_loop to put the mute in.")
    return loops


def _sp_open(names: list[str], cr: str) -> tuple[str, int]:
    parts = []
    for lo, hi in _ranges(names):
        if lo == 0:
            parts += [f"with_fx :hpf, cutoff: {_midi(hi)} do"] * SONICPI_PASS_STAGES
        elif hi is None:
            parts += [f"with_fx :lpf, cutoff: {_midi(lo)} do"] * SONICPI_PASS_STAGES
        else:
            span = math.log2(hi / lo)
            k = max(1, math.ceil(span / SONICPI_EQ_OCTAVES - 1e-9))
            for n in range(k):
                parts.append(f"with_fx :band_eq, freq: {_midi(lo * (hi / lo) ** ((n + 0.5) / k))}, res: {SONICPI_RES}, db: {SONICPI_DB} do")
    return "  " + "; ".join(parts) + f" # {MARK}: {','.join(names)}{cr}", len(parts)


# ---- public --------------------------------------------------------------------------------------------------------------------

def _refuse_engine(engine: str) -> None:
    if engine in REASONS:
        raise Unsupported(REASONS[engine])
    if engine not in SUPPORTED:
        raise Unsupported(f"Band mutes are not available for the {engine} engine.")
    if engine == "sonicpi" and not SONICPI_ENABLED:
        raise Unsupported("Band mutes for Sonic Pi are switched off: the render did not meet the band levels.")


def _analyse(engine: str, text: str):
    """(base lines without our block, muted names, insertion data) or raises Unsupported."""
    lines = text.split("\n")
    if engine == "sonicpi":
        base, sets = _sp_strip(lines)
        loops = _sp_loops(base)
        # a band counts as muted only when EVERY live_loop carries it: a loop added or pasted in later without the mute makes the code
        # state 'partly muted', which the editor reports as nothing muted so the next save writes the block into all loops
        muted = [] if len(sets) != len(loops) else sorted(set.intersection(*map(set, sets)), key=bandmod.BAND_NAMES.index)
        return base, muted, loops
    cc = ";" if engine == "csound" else "#"
    base, muted = _strip_block(lines, cc)
    if engine == "python":
        return base, muted, _py_site("\n".join(base))
    return base, muted, _cs_site(base)


def inspect(engine: str, entry: str, text: str) -> dict:
    """{"supported", "reason", "muted"}: the muted bands as the markers in the text say; never raises for unsupported text."""
    try:
        _refuse_engine(engine)
        _, muted, _ = _analyse(engine, text)
    except Unsupported as e:
        return {"supported": False, "reason": str(e), "muted": []}
    return {"supported": True, "reason": None, "muted": muted}


def transform(engine: str, entry: str, text: str, bands) -> str:
    """The text with exactly `bands` muted (an empty list removes the block). Raises Unsupported."""
    names = _names(bands)
    _refuse_engine(engine)
    if len(names) == len(bandmod.BAND_NAMES):
        raise Unsupported("Muting every band leaves silence: leave at least one band on.")
    base, _, site = _analyse(engine, text)
    cr = _nl(text)
    if not names:
        return "\n".join(base)
    if engine == "sonicpi":
        opener, depth = _sp_open(names, cr)
        out = list(base)
        for do_i, end_i in reversed(site):
            out.insert(end_i, "  " + "; ".join(["end"] * depth) + f" # {MARK}-end{cr}")
            out.insert(do_i + 1, opener)
        return "\n".join(out)
    cc = ";" if engine == "csound" else "#"
    if engine == "python":
        at, ind, sfname = site
        body = _py_block(names, ind, sfname)
    else:
        at, ind, left, right = site
        body = _cs_block(names, ind, left, right)
    block = [_header(cc, names, ind, cr)] + [l + cr for l in body] + [_footer(cc, ind, cr)]
    return "\n".join(base[:at] + block + base[at:])
