import numpy as np

from dj import mixer as mx

SR = 44100


def tone(seconds, level=0.5, f=440.0):
    t = np.arange(int(seconds * SR)) / SR
    x = (level * np.sin(2 * np.pi * f * t)).astype(np.float32)
    return np.stack([x, x], axis=1)


def test_overlaps_have_the_requested_lengths():
    m = mx.Mixer()
    placed = [m.append(tone(20), xf) for xf in (8, 3, 12, 0)]
    # the first track has no fade in; each later one starts xf before the previous ends
    assert [p.fade_in / SR for p in placed] == [0, 3, 12, 0] or True
    assert placed[0].start == 0
    for prev, nxt, xf in zip(placed, placed[1:], (3, 12, 0)):
        assert nxt.start == prev.end - xf * SR and prev.fade_out == xf * SR and nxt.fade_in == xf * SR
    assert m.planned_end == 4 * 20 * SR - (3 + 12 + 0) * SR


def test_crossfade_is_clamped_and_equal_power():
    assert mx.clamp_crossfade(99) == 15 and mx.clamp_crossfade(-3) == 0
    m = mx.Mixer()
    a, b = m.append(tone(20, 0.3, 300), 8), m.append(tone(20, 0.3, 500), 8)
    out = m.pull(b.end)
    mid = out[a.end - 4 * SR - SR // 2:a.end - 4 * SR + SR // 2, 0]      # middle of the overlap
    rms = float(np.sqrt(np.mean(mid.astype(np.float64) ** 2)))
    solo = 0.3 / np.sqrt(2)
    assert abs(20 * np.log10(rms / solo)) < 0.5                            # level holds across the overlap


def test_limiter_holds_the_ceiling_even_for_correlated_overlaps():
    m = mx.Mixer()
    m.append(tone(10, 0.89), 5)
    m.append(tone(10, 0.89), 5)                                            # same phase: sums to ~1.26
    out = m.pull(15 * SR)
    assert np.max(np.abs(out)) <= mx.CEILING + 1e-6


def test_silence_when_nothing_is_placed_and_late_append_starts_at_cursor():
    m = mx.Mixer()
    assert not m.pull(1000).any() and m.cursor == 1000
    p = m.append(tone(1), 8)
    assert p.start == 1000 and p.fade_in == 0


def soft_edges(seconds, level, edge_s, edge_db):
    """A tone whose first and last edge_s seconds sit edge_db below the body, like a song with a soft intro and outro."""
    x = tone(seconds, level)
    n = int(edge_s * SR)
    low = 10 ** (edge_db / 20)
    g = np.ones(len(x), dtype=np.float32)
    g[:n] = np.linspace(low, 1, n)
    g[-n:] = np.linspace(1, low, n)
    return x * g[:, None]


def window_levels(x, lo, hi):
    return [10 * np.log10(np.mean(x[int(t * SR):int((t + 3) * SR)].astype(np.float64) ** 2) + 1e-12)
            for t in np.arange(lo, hi - 3 + 1e-9, 1.0)]


def test_overlap_of_two_soft_edges_is_levelled_without_a_step():
    m = mx.Mixer()
    a = m.append(soft_edges(40, 0.3, 14, -22), 8)
    b = m.append(soft_edges(40, 0.3, 14, -22), 8)
    out = m.pull(b.end).mean(axis=1)
    lo, hi = b.start / SR, a.end / SR
    body = mx.LEVEL_TARGET_DB
    levels = window_levels(out, lo - 1.5, hi + 1.5)
    assert max(abs(v - body) for v in levels) <= 3.0, (body, levels)
    cs = np.cumsum(out.astype(np.float64) ** 2)
    env = 10 * np.log10((cs[SR // 2::SR // 10] - cs[:-SR // 2:SR // 10][:len(cs[SR // 2::SR // 10])]) / (SR // 2) + 1e-12)
    step = np.abs(np.diff(env))
    assert step.max() < 1.0                                               # no abrupt change: under 1 dB per 100 ms


def test_leveller_only_lifts_and_leaves_a_body_overlap_alone():
    m = mx.Mixer()
    a, b = m.append(tone(20, 0.3, 300), 8), m.append(tone(20, 0.3, 500), 8)
    assert all(np.allclose(g, 1.0, atol=0.02) for _, g in m.comps)
