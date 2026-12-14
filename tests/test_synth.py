"""Also run directly with the image's Python, without adding pytest to it."""
from pathlib import Path
import unittest


def _centroid(pcm, sr=44100):
    import numpy as np

    mono = pcm.mean(axis=0)
    spectrum = np.abs(np.fft.rfft(mono))
    return float((spectrum * np.fft.rfftfreq(len(mono), 1 / sr)).sum() / spectrum.sum())


def _note(synth, midi=57):
    notes = [(bytes([144, midi, 100]), 0.0), (bytes([128, midi, 0]), 0.6)]
    return synth(notes, duration=1.5, sample_rate=44100)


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


class SynthVoices(unittest.TestCase):
    def setUp(self):
        for name in ("Surge XT", "Dexed"):
            if not Path(f"/usr/lib/vst3/{name}.vst3").exists():
                self.skipTest(f"{name} absent")

    def test_argument_validation(self):
        from dj_synth import instrument

        for args, kwargs in [
            (("Dexed",), {"program": 32}), (("Dexed",), {"program": -1}), (("Dexed",), {"program": True}),
            (("Dexed", "x"), {}), (("Surge XT",), {"program": 1}), (("Surge XT",), {"recipe": "nope"}),
            (("Surge XT", "Basses/Nope"), {}), (("Surge XT",), {"params": {"no_such_param": 1}}),
        ]:
            with self.subTest(args=args, kwargs=kwargs), self.assertRaises(ValueError):
                instrument(*args, **kwargs)

    def test_dexed_programs_differ(self):
        from dj_synth import instrument

        centroids = {p: _centroid(_note(instrument("Dexed", program=p))) for p in (0, 1, 5)}
        self.assertEqual(instrument("Dexed", program=5).parameters["program"].string_value.strip(), "Lavitar  Y".strip())
        self.assertGreater(centroids[1], 2 * centroids[0])
        self.assertGreater(centroids[5], 2 * centroids[0])

    def test_surge_recipes_differ(self):
        import numpy as np
        from dj_synth import SURGE_RECIPES, instrument

        rendered = {}
        for recipe in SURGE_RECIPES:
            pcm = _note(instrument("Surge XT", recipe=recipe), 40 if recipe == "bass" else 57)
            self.assertTrue(np.isfinite(pcm).all())
            self.assertGreater(np.max(np.abs(pcm)), 1e-3, recipe)
            rendered[recipe] = _centroid(pcm)
        self.assertLess(rendered["bass"], 600)
        self.assertGreater(rendered["pluck"], 1500)
        self.assertGreater(rendered["brass_lead"], 1.5 * rendered["string_pad"] * 0.9)
        self.assertGreater(rendered["pluck"], 3 * rendered["soft_keys"])

    def test_filter_params_reach_the_audio(self):
        from dj_synth import instrument

        dark = _centroid(_note(instrument("Surge XT", params={"a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 150})))
        open_ = _centroid(_note(instrument("Surge XT", params={"a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 8000})))
        self.assertGreater(open_, 3 * dark)

    def test_params_keep_the_selected_patch(self):
        from dj_synth import instrument

        for patch, marker in [("Leads/Classic Lead 1", b"classic lead 1"), ("Pads/Bell Pad", b"bell pad")]:
            with self.subTest(patch=patch):
                synth = instrument("Surge XT", patch, params={"a_filter_1_cutoff": 150})
                _note(synth)
                self.assertIn(marker, synth.preset_data.lower())
                self.assertEqual(synth.parameters["a_filter_1_cutoff"].string_value.split()[0], "150.00")


if __name__ == "__main__":
    unittest.main()
