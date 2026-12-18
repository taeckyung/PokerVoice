import glob
import os
import re
import string
import unittest

import common
import i18n
from i18n import DEFAULT_LANGUAGE, LANGUAGES, STRINGS, tr

# Hangul (syllables, jamo, compatibility jamo), kana, CJK ideographs (incl. extension A).
CJK = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")


def fields(text):
    """Placeholder names of a format string, e.g. '{s:.1f}' -> 's'."""
    return sorted(name for _lit, name, _spec, _conv in string.Formatter().parse(text) if name is not None)


class TableTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language(DEFAULT_LANGUAGE)

    def test_languages_and_default(self):
        self.assertEqual(LANGUAGES, {"en": "English", "ko": "한국어", "zh": "简体中文", "ja": "日本語"})
        self.assertEqual(DEFAULT_LANGUAGE, "en")
        self.assertEqual(i18n.get_language(), "en")
        self.assertEqual(set(STRINGS), set(LANGUAGES))

    def test_all_languages_have_identical_key_sets(self):
        reference = set(STRINGS["en"])
        for lang, table in STRINGS.items():
            with self.subTest(lang=lang):
                self.assertEqual(set(table) - reference, set(), "extra keys")
                self.assertEqual(reference - set(table), set(), "missing keys")

    def test_format_placeholders_match_across_languages(self):
        for key, text in STRINGS["en"].items():
            for lang, table in STRINGS.items():
                with self.subTest(key=key, lang=lang):
                    self.assertEqual(fields(table[key]), fields(text))

    def test_every_text_is_formattable_with_its_own_fields(self):
        for lang, table in STRINGS.items():
            for key, text in table.items():
                names = fields(text)
                if names:
                    with self.subTest(key=key, lang=lang):
                        text.format(**{n: 1 for n in names})

    def test_keys_are_dotted_english_identifiers(self):
        for key in STRINGS["en"]:
            self.assertRegex(key, r"^[a-z_]+(\.[a-z_]+)+$")

    def test_no_empty_texts(self):
        for lang, table in STRINGS.items():
            for key, text in table.items():
                with self.subTest(key=key, lang=lang):
                    self.assertTrue(text.strip())

    def test_tr_lookup_fallbacks_and_unknown_language(self):
        i18n.set_language("ko")
        self.assertEqual(tr("state.pass"), "통과 중")
        self.assertEqual(tr("fmt.seconds", s=1.26), "1.3초")
        self.assertEqual(tr("no.such.key"), "no.such.key")
        i18n.set_language("xx")
        self.assertEqual(i18n.get_language(), "en")
        i18n.set_language("zh")
        saved = STRINGS["zh"].pop("state.pass")
        try:
            self.assertEqual(tr("state.pass"), "Active")  # missing key falls back to English
        finally:
            STRINGS["zh"]["state.pass"] = saved

    def test_english_wording(self):
        en = STRINGS["en"]
        self.assertEqual(en["state.pass"], "Active")
        self.assertEqual((en["power.on"], en["power.off"]), ("Start", "Stop"))
        self.assertEqual((en["tray.on"], en["tray.off"]), ("Start filter", "Stop filter"))
        self.assertEqual(en["meter.score"], "Sigh score (line = mute threshold)")

    def test_product_and_device_names_are_not_translated(self):
        for lang, table in STRINGS.items():
            for key in ("hint.cable",):
                self.assertIn("VB-Audio Virtual Cable", table[key])
            self.assertIn("CABLE", table["error.default_is_cable"])


class SourceTests(unittest.TestCase):
    def test_no_cjk_text_in_app_sources_other_than_i18n(self):
        paths = glob.glob(os.path.join(common.APP, "*.py")) + glob.glob(os.path.join(common.APP, "*.pyw"))
        self.assertGreater(len(paths), 5)
        for path in paths:
            if os.path.basename(path) == "i18n.py":
                continue
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    with self.subTest(file=os.path.basename(path), line=n):
                        self.assertIsNone(CJK.search(line), line.strip())

    def test_presets_keep_their_gate_numbers_and_have_no_labels(self):
        from presets import PRESETS

        self.assertEqual(PRESETS, {
            "safe": {"on_th": 0.95, "off_th": 0.3, "on_frames": 10, "off_frames": 8},
            "balanced": {"on_th": 0.9, "off_th": 0.3, "on_frames": 5, "off_frames": 8},
            "fast": {"on_th": 0.7, "off_th": 0.3, "on_frames": 3, "off_frames": 8},
        })
        for pid in PRESETS:
            for lang in LANGUAGES:
                self.assertIn("preset." + pid, STRINGS[lang])
                self.assertIn("preset.desc." + pid, STRINGS[lang])


if __name__ == "__main__":
    unittest.main()
