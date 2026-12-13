"""Also run directly with the image's Python, without adding pytest to it."""
from pathlib import Path
import unittest


class SynthSmoke(unittest.TestCase):
    def test_factory_notes(self):
        import numpy as np

        for name, patch, marker in [
            ("Surge XT", "Leads/Classic Lead 1", b'Classic lead 1'),
            ("Surge XT", "Pads/Bell Pad", b'Bell Pad'),
            ("Dexed", None, b'Say Again.'),
        ]:
            with self.subTest(name=name, patch=patch):
                if not Path(f"/usr/lib/vst3/{name}.vst3").exists():
                    self.skipTest(f"{name} absent")
                from dj_synth import instrument

                synth = instrument(name, patch)
                notes = [(bytes([144, 64, 100]), 0.0), (bytes([128, 64, 0]), 0.6)]
                pcm = synth(notes, duration=1.0, sample_rate=44100)
                self.assertIn(marker.lower(), synth.preset_data.lower()[:13000])
                self.assertEqual(pcm.shape, (2, 44100))
                self.assertTrue(np.isfinite(pcm).all())
                self.assertGreater(np.max(np.abs(pcm)), 1e-5)


if __name__ == "__main__":
    unittest.main()
