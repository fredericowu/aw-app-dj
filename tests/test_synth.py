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


BANKS = Path("/usr/share/dj-instruments")
# One in-range note per instrument (MIDI), inside each bank's measured sounding range.
SAMPLED_NOTES = {"Electric Bass": 36, "Drum Kit": 48, "Contrabass": 40, "Upright Bass": 40, "Cello": 48, "Trombone": 55,
                 "Bassoon": 55, "Tenor Sax": 60, "Alto Sax": 67}


def _sampled_note(name):
    from dj_synth import instrument

    midi = SAMPLED_NOTES.get(name, 62)
    return instrument(name)([(bytes([144, midi, 100]), 0.0), (bytes([128, midi, 0]), 0.8)], duration=1.5, sample_rate=44100)


class SampledInstruments(unittest.TestCase):
    """Skipped where the banks are absent (a bare checkout); the image CI step sets DJ_REQUIRE_INSTRUMENTS=1,
    which turns absence into a failure."""

    def setUp(self):
        import os

        if not BANKS.is_dir():
            if os.environ.get("DJ_REQUIRE_INSTRUMENTS"):
                self.fail(f"{BANKS} is missing")
            self.skipTest("sampled banks absent")

    def test_every_name_renders_in_the_level_band(self):
        import numpy as np
        from dj_synth import SAMPLED

        self.assertEqual(len(SAMPLED), 25)
        for name in SAMPLED:
            with self.subTest(name=name):
                pcm = _sampled_note(name)
                self.assertEqual(pcm.shape, (2, 66150))
                self.assertEqual(pcm.dtype, np.float32)
                self.assertTrue(np.isfinite(pcm).all())
                peak = 20 * np.log10(np.max(np.abs(pcm)) + 1e-12)
                self.assertTrue(-15 < peak < -8, f"{name} peak {peak:.1f} dBFS")

    def test_all_eleven_banks_and_licences_are_installed(self):
        import hashlib

        dirs = sorted(d.name for d in BANKS.iterdir() if d.is_dir())
        self.assertEqual(len(dirs), 11, dirs)
        for d in dirs:
            docs = [f for f in (BANKS / d).iterdir() if f.suffix.lower() in (".txt", ".md")]
            self.assertTrue(docs, f"{d}: no licence or readme text beside the bank")
        for line in (BANKS / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split(None, 1)
            self.assertEqual(hashlib.sha256((BANKS / name.strip()).read_bytes()).hexdigest(), digest, name)

    def test_unknown_name_and_plugin_kwargs_raise(self):
        from dj_synth import instrument

        with self.assertRaises(ValueError) as caught:
            instrument("Kazoo")
        self.assertIn("Grand Piano", str(caught.exception))
        for kwargs in ({"program": 3}, {"preset": "x"}, {"recipe": "bass"}, {"params": {}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                instrument("Grand Piano", **kwargs)

    def test_midi_contract(self):
        import numpy as np
        from dj_synth import instrument

        piano = instrument("Grand Piano")
        on, off = (bytes([144, 60, 100]), 0.0), (bytes([128, 60, 0]), 0.2)
        for bad in (bytes([192, 5]), bytes([208, 40]), bytes([176, 10, 64]), b"\xf8"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                piano([(bad, 0.0)], duration=0.5)
        a = piano([on, off], duration=1.5)
        self.assertTrue(np.array_equal(a, piano([on, off], duration=1.5)), "render is not deterministic")
        held = piano([on, (bytes([176, 64, 127]), 0.1), off], duration=1.5)
        self.assertGreater(float(np.abs(held[:, 33000:]).max()), 2 * float(np.abs(a[:, 33000:]).max()))
        bent = piano([on, (bytes([224, 0, 96]), 0.05), off], duration=1.5)
        self.assertFalse(np.allclose(a, bent))
        self.assertEqual(piano([(bytes([144, 60, 0]), 0.0)], duration=0.5).shape, (2, 22050))

    def test_channels_are_independent(self):
        import numpy as np
        from dj_synth import instrument

        piano = instrument("Grand Piano")
        ch0, ch1 = (bytes([144, 60, 100]), 0.0), (bytes([145, 67, 100]), 0.0)
        both = piano([ch0, ch1], duration=1.0)
        mute1 = piano([(bytes([177, 7, 0]), 0.0), ch0, ch1], duration=1.0)
        only0 = piano([ch0], duration=1.0)
        only1 = piano([ch1], duration=1.0)
        mute0 = piano([(bytes([176, 7, 0]), 0.0), ch0, ch1], duration=1.0)
        self.assertTrue(np.allclose(mute1, only0, atol=1e-4), "CC7 on channel 1 must leave channel 0 alone")
        self.assertTrue(np.allclose(mute0, only1, atol=1e-4), "CC7 on channel 0 must leave channel 1 alone")
        self.assertGreater(float(np.abs(both - only0).max()), 0.01)

    def test_missing_preset_raises(self):
        import dj_synth

        saved = dj_synth.SAMPLED["Grand Piano"]
        dj_synth.SAMPLED["Grand Piano"] = (*saved[:2], 99, 99, saved[4])
        try:
            with self.assertRaisesRegex(RuntimeError, "cannot select bank 99, program 99"):
                dj_synth.instrument("Grand Piano")([(bytes([144, 60, 100]), 0.0)], duration=0.5)
        finally:
            dj_synth.SAMPLED["Grand Piano"] = saved

    def test_drum_map_sounds(self):
        import numpy as np
        from dj_synth import DRUMS, instrument

        kit = instrument("Drum Kit")
        for part, note in DRUMS.items():
            with self.subTest(part=part):
                pcm = kit([(bytes([153, note, 110]), 0.0)], duration=1.0)
                self.assertGreater(float(np.abs(pcm).max()), 0.01)

    def test_three_banks_in_sequence_stay_under_450_mb(self):
        import subprocess
        import sys

        code = (
            "import resource, dj_synth\n"
            "for n in ('Grand Piano', 'Drum Kit', 'Strings'):\n"
            "    dj_synth.instrument(n)([(bytes([144, 60 if n != 'Drum Kit' else 48, 100]), 0.0)], duration=20)\n"
            "print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)\n")
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
        self.assertLess(int(out.stdout.split()[-1]), 450, out.stdout)


if __name__ == "__main__":
    unittest.main()
