import math

import numpy as np
import pytest

from dj import checks

SR = 44100


def music(seconds=60.0, db=-18.0, seed=0):
    """Band-limited noise burst train: deterministic stand-in for a track."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    x = rng.standard_normal((n, 2))
    x *= (0.6 + 0.4 * np.sin(np.arange(n) / SR * 2 * math.pi * 2))[:, None]
    return x / np.abs(x).max() * 10 ** (db / 20)


def measure(x):
    return checks.analyse(checks.to_pcm16(x), SR)


def test_good_track_passes_after_gain_to_target():
    x = music(db=-8)
    g = checks.normalise_gain_db(x, SR)
    st = measure(x * 10 ** (g / 20))
    assert checks.verdict(st) == []
    assert abs(st["loudness_lufs"] - checks.TARGET_LUFS) < 0.2


@pytest.mark.parametrize("seconds,ok", [(59.0, False), (60.5, True), (64.5, True), (180.0, True), (299.5, True), (301.0, False)])
def test_duration_window(seconds, ok):
    x = music(seconds)
    x = x * 10 ** (checks.normalise_gain_db(x, SR) / 20)
    why = checks.verdict(measure(x))
    assert any("duration" in w for w in why) is (not ok)


def test_silent_gap_fails_but_quiet_start_and_end_do_not():
    x = music()
    x = x * 10 ** (checks.normalise_gain_db(x, SR) / 20)
    # silent first 0.4 s and final 1.5 s are inside the allowance
    x[: int(0.4 * SR)] = 0
    x[-int(1.5 * SR):] = 0
    assert checks.quiet_windows(x, SR) == []
    # a 3 s hole in the middle is not
    y = x.copy()
    y[int(20 * SR): int(23 * SR)] = 0
    assert checks.quiet_windows(y, SR)
    assert any("silent" in w for w in checks.verdict(measure(y)))


def test_all_zero_track_fails_without_crashing():
    st = measure(np.zeros((int(60 * SR), 2)))
    why = checks.verdict(st)
    assert any("silent" in w for w in why) and any("loudness" in w for w in why)


def test_clipping_counts_full_scale_samples():
    x = music(db=-6)
    x[1000:1010, 0] = 1.5
    st = measure(x)
    assert st["clipped_samples"] == 10
    assert any("clipped" in w for w in checks.verdict(st))


def test_peak_ceiling():
    x = music(db=-0.5)
    why = checks.verdict(measure(x))
    assert any("peak" in w for w in why)


def test_loudness_tolerance_is_one_lu():
    x = music()
    base = checks.normalise_gain_db(x, SR)
    for off, ok in ((0.9, True), (1.2, False), (-1.2, False)):
        st = measure(x * 10 ** ((base + off) / 20))
        assert any("loudness" in w for w in checks.verdict(st)) is (not ok)


def test_mono_and_wrong_rate_are_rejected():
    st = measure(music())
    st["channels"] = 1
    assert any("stereo" in w for w in checks.verdict(st))
    st["channels"], st["sample_rate"] = 2, 48000
    assert any("sample rate" in w for w in checks.verdict(st))


@pytest.mark.parametrize("seconds,kept", [(54.9, False), (55.0, True), (58.0, True), (59.99, True), (60.0, False), (120.0, False)])
def test_grandfather_duration_only_forgives_the_old_floor_band(seconds, kept):
    from dj import render
    st = measure(music(seconds))
    why = checks.verdict(st)
    left, warning = render.grandfather_duration(why, st)
    assert (warning is not None) is kept
    assert any("duration" in w for w in left) is (not kept and any("duration" in w for w in why))


def test_grandfather_keeps_every_other_failure():
    from dj import render
    st = measure(np.zeros((int(58 * SR), 2)))
    left, warning = render.grandfather_duration(checks.verdict(st), st)
    assert warning and any("silent" in w for w in left) and not any(w.startswith("duration") for w in left)
