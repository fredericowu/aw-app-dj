"""Ground truth of songs/dotted-lanterns/song.py, written from its tables (song.py:34 SECTIONS, :58-60 CHORDS/ROOTS/TRIADS)
and its generating loops. Times are the nominal grid (swing 0.17 on odd 16ths, no jitter); song.py itself is not edited.
The melody is the vibraphone hook only (hook and drop sections and the first outro bar), the rest is accompaniment."""
BPM, SWING = 96, 0.17
SECTIONS = [("intro", 4), ("groove", 4), ("hook", 4), ("build", 2), ("drop", 6), ("outro", 4)]
# Section truth is the AUDIBLE boundaries only (card 4415bf3b decision): the build (bar 12) and the outro label (bar 20) change nothing
# a listener or the analysis can hear, the groove stops at bar 22. SECTIONS above stays the structural table that drives the notes.
AUDIBLE_SECTIONS = [("intro", 0), ("groove", 4), ("hook", 8), ("drop", 14), ("tail", 22)]
ROOTS_MIDI = [45, 43, 41, 40]
TRIADS = [(69, 72, 76), (67, 71, 74), (65, 69, 72), (64, 67, 71)]


def truth() -> dict:
    beat = 60 / BPM
    step, bar_s = beat / 4, 4 * beat
    def t_of(bar, s):
        return bar * bar_s + s * step + (SWING * step if s % 2 else 0.0)
    bars, b = [], 0
    for name, n in SECTIONS:
        bars += [(name, i) for i in range(n)]
        b += n
    mel, bass = [], []
    for bar, (sec, rel) in enumerate(bars):
        if sec in ("hook", "drop") or (sec == "outro" and rel == 0):
            tri, lift = TRIADS[bar % 4], (12 if sec == "drop" and rel >= 3 else 0)
            for k, s in enumerate((0, 3, 6)):
                mel.append({"onset_s": round(t_of(bar, s), 4), "dur_s": round(step * (2.6 if k < 2 else 3.4), 4), "pitch": tri[k] + lift})
            mel.append({"onset_s": round(t_of(bar, 14), 4), "dur_s": round(step * 2, 4), "pitch": TRIADS[(bar + 1) % 4][0] + lift})
        plays = sec in ("groove", "hook", "drop") or (sec == "outro" and rel < 2)
        pat = [(0, 3), (3, 3), (7, 2), (10, 4)] if sec != "drop" else [(0, 3), (3, 3), (6, 2), (10, 3), (14, 2)]
        # bass root per beat: the pitch class of the bass note sounding at the beat, None when the bass is silent
        for beat_i in range(4):
            if not plays:
                bass.append(None)
            else:
                bass.append(ROOTS_MIDI[bar % 4] % 12)
    return {"id": "dotted-lanterns", "bpm": BPM, "key": {"tonic": "A", "mode": "minor"}, "n_bars": len(bars),
            "sections": [{"name": n, "start_bar": sb} for n, sb in AUDIBLE_SECTIONS],
            "chord_roots": [ROOTS_MIDI[b % 4] % 12 for b in range(len(bars))], "bass_roots": bass, "melody": mel}
