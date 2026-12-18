import json
import os
import tempfile
import unittest

import common  # noqa: F401
import config
from presets import DEFAULT_PRESET


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
        self.path = os.path.join(self.dir, "sub", "config.json")

    def test_defaults(self):
        c = config.Config()
        self.assertEqual(c.preset, DEFAULT_PRESET)
        self.assertEqual(c.preset, "safe")
        self.assertEqual(c.output_device, "CABLE Input")
        self.assertIsNone(c.input_device)
        self.assertIsNone(c.monitor_device)
        self.assertFalse(c.start_minimized)
        self.assertFalse(c.autostart)

    def test_missing_file_gives_defaults(self):
        self.assertEqual(config.load(self.path), config.Config())

    def test_round_trip(self):
        c = config.Config(input_device="Yeti", monitor_device="Headphones", preset="fast", start_minimized=True, autostart=True)
        config.save(c, self.path)
        self.assertEqual(config.load(self.path), c)
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_corrupt_file(self):
        os.makedirs(os.path.dirname(self.path))
        for text in ("{not json", "[1, 2]", ""):
            with open(self.path, "w") as f:
                f.write(text)
            self.assertEqual(config.load(self.path), config.Config())

    def test_unknown_preset_and_unknown_keys(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            json.dump({"preset": "turbo", "input_device": "Yeti", "nonsense": 1, "autostart": "yes"}, f)
        c = config.load(self.path)
        self.assertEqual(c.preset, DEFAULT_PRESET)
        self.assertEqual(c.input_device, "Yeti")
        self.assertFalse(c.autostart)

    def test_language_default_round_trip_and_validation(self):
        self.assertEqual(config.Config().language, "en")
        for code in ("en", "ko", "zh", "ja"):
            config.save(config.Config(language=code), self.path)
            self.assertEqual(config.load(self.path).language, code)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        for bad in ("fr", "", None, 3, ["ko"]):
            with open(self.path, "w") as f:
                json.dump({"language": bad, "preset": "fast"}, f)
            c = config.load(self.path)
            self.assertEqual(c.language, "en")
            self.assertEqual(c.preset, "fast")  # other values survive

    def test_old_file_without_language_loads_as_english(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            json.dump({"preset": "balanced", "autostart": True}, f)
        c = config.load(self.path)
        self.assertEqual(c.language, "en")
        self.assertEqual(c.preset, "balanced")
        self.assertTrue(c.autostart)

    def test_env_override(self):
        old = os.environ.get("POKERVOICE_CONFIG")
        os.environ["POKERVOICE_CONFIG"] = self.path
        try:
            self.assertEqual(config.config_path(), self.path)
        finally:
            if old is None:
                del os.environ["POKERVOICE_CONFIG"]
            else:
                os.environ["POKERVOICE_CONFIG"] = old


if __name__ == "__main__":
    unittest.main()
