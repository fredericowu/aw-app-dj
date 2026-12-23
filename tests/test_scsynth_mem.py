"""scsynth's realtime memory pool (-m) on the offline stage both score engines share."""
from dj import engines


def _cmd(monkeypatch, tmp_path):
    seen = []

    def fake_run(cmd, work, name, assets=None):
        seen.append(cmd)
        (tmp_path / "raw.wav").write_bytes(b"x")
        return ""
    monkeypatch.setattr(engines, "_run", fake_run)
    engines._nrt(tmp_path / "score.osc", tmp_path / "raw.wav", tmp_path, tmp_path)
    return seen[0]


def _mem(cmd):
    return cmd[cmd.index("-m") + 1]


def test_default_is_256_mb(monkeypatch, tmp_path):
    monkeypatch.delenv("DJ_SCSYNTH_MEM_KB", raising=False)
    assert _mem(_cmd(monkeypatch, tmp_path)) == "262144"


def test_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("DJ_SCSYNTH_MEM_KB", "524288")
    assert _mem(_cmd(monkeypatch, tmp_path)) == "524288"


def test_bad_values_fall_back(monkeypatch):
    for bad in ("", "abc", "0", "-5", "1.5", "99999999999"):
        monkeypatch.setenv("DJ_SCSYNTH_MEM_KB", bad)
        assert engines.sc_mem_kb() == engines.SC_MEM_KB_DEFAULT, bad
