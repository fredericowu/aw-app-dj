from dj import hls

PL = """#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:4
#EXT-X-MEDIA-SEQUENCE:7
#EXT-X-DISCONTINUITY
#EXT-X-PROGRAM-DATE-TIME:2026-12-09T10:00:00.250+0000
#EXTINF:4.011,
seg00000007.ts
#EXT-X-PROGRAM-DATE-TIME:2026-12-09T10:00:04.261+0000
#EXTINF:3.989,
seg00000008.ts
"""


def test_parse_and_rewrite():
    p = hls.parse_playlist(PL)
    assert p["media_sequence"] == 7 and [e["seq"] for e in p["entries"]] == [7, 8]
    assert p["entries"][0]["discontinuity"] and not p["entries"][1]["discontinuity"]
    assert abs(p["entries"][1]["pdt"] - p["entries"][0]["pdt"] - 4.011) < 1e-6
    out = hls.rewrite_playlist(PL)
    assert "segment?n=7" in out and "segment?n=8" in out and "seg0000" not in out


def test_next_sequence_rises_across_restarts(tmp_path):
    assert hls.next_sequence(tmp_path) == 0
    (tmp_path / "seg00000012.ts").write_bytes(b"x")
    assert hls.next_sequence(tmp_path) == 13
    (tmp_path / hls.PLAYLIST).write_text(PL)
    assert hls.next_sequence(tmp_path) == 13
