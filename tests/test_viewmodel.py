import time
import unittest

import common
import viewmodel as vm


def snap(**kw):
    s = {"running": True, "error": None, "muted": False, "bypass": False}
    s.update(kw)
    return s


class ViewModelTests(unittest.TestCase):
    def setUp(self):
        common.use_language(self, "ko")  # the assertions below are the Korean wording

    def test_state_text(self):
        self.assertEqual(vm.state_text(snap()), "통과 중")
        self.assertEqual(vm.state_text(snap(muted=True)), "차단 중")
        self.assertEqual(vm.state_text(snap(running=False)), "꺼짐")
        self.assertEqual(vm.state_text(snap(bypass=True, muted=True)), "바이패스")
        self.assertEqual(vm.state_text(snap(error="장치 없음", running=False)), "오류")
        self.assertEqual(vm.error_text(snap(error="장치 없음", running=False)), "장치 없음")
        self.assertEqual(vm.error_text(snap()), "")

    def test_state_key_and_color(self):
        self.assertEqual(vm.state_key(snap()), "pass")
        self.assertEqual(vm.state_key(snap(muted=True)), "muted")
        self.assertNotEqual(vm.state_color("pass"), vm.state_color("muted"))
        self.assertEqual(vm.state_color("off"), vm.state_color("bypass"))

    def test_power_button(self):
        self.assertEqual(vm.power_button_text(snap()), "끄기")
        self.assertEqual(vm.power_button_text(snap(running=False)), "켜기")

    def test_level(self):
        self.assertEqual(vm.level_fraction(0), 1.0)
        self.assertEqual(vm.level_fraction(-120), 0.0)
        self.assertAlmostEqual(vm.level_fraction(-30), 0.5)
        self.assertEqual(vm.format_level(-23.4), "-23 dB")
        self.assertEqual(vm.format_level(-120), "무음")

    def test_prob_and_threshold(self):
        self.assertEqual(vm.format_prob(0.456), "0.46")
        self.assertEqual(vm.threshold_fraction("safe"), 0.95)

    def test_seconds_latency_glitches(self):
        self.assertEqual(vm.format_seconds(1.26), "1.3초")
        self.assertEqual(vm.format_seconds(75), "1분 15초")
        self.assertEqual(vm.format_latency(0), "-")
        self.assertEqual(vm.format_latency(41.6), "42 ms")
        self.assertEqual(vm.format_glitches(2, 1), "3 (드롭 2 / 언더런 1)")

    def test_events(self):
        t = time.mktime((2026, 12, 15, 14, 3, 21, 0, 0, -1))
        self.assertEqual(vm.format_event(t, 1.234), "14:03:21  1.23초")
        events = [(t + i, 0.5) for i in range(15)]
        lines = vm.recent_events(events, 10)
        self.assertEqual(len(lines), 10)
        self.assertEqual(lines[0], "14:03:35  0.50초")  # newest first
        self.assertEqual(vm.recent_events([], 10), [])

    def test_spans(self):
        self.assertEqual(vm.format_spans([(2.31, 3.1), (5.0, 5.5)]), "2.31–3.10초, 5.00–5.50초")
        self.assertEqual(vm.format_spans([]), "차단된 구간 없음")

    def test_selftest_status(self):
        self.assertEqual(vm.selftest_status_text("recording", 0.5), "녹음 중… 50%")
        self.assertEqual(vm.selftest_status_text("ready", 1.0), "녹음 완료")
        self.assertEqual(vm.selftest_status_text("idle", 0.0), "대기 중")

    def test_preset_labels(self):
        self.assertEqual([p for p, _ in vm.preset_labels()], ["safe", "balanced", "fast"])
        self.assertEqual([label for _p, label in vm.preset_labels()], ["안전", "균형", "빠름"])
        self.assertEqual(vm.preset_description("safe"), "말 끊김 최소")


class ViewModelEnglishTests(unittest.TestCase):
    def setUp(self):
        common.use_language(self, "en")

    def test_state_and_power(self):
        self.assertEqual(vm.state_text(snap()), "Active")
        self.assertEqual(vm.state_text(snap(muted=True)), "Muted")
        self.assertEqual(vm.state_text(snap(running=False)), "Off")
        self.assertEqual(vm.state_text(snap(error="x", running=False)), "Error")
        self.assertEqual(vm.power_button_text(snap()), "Stop")
        self.assertEqual(vm.power_button_text(snap(running=False)), "Start")

    def test_numbers(self):
        self.assertEqual(vm.format_seconds(1.26), "1.3 s")
        self.assertEqual(vm.format_seconds(75), "1 min 15 s")
        self.assertEqual(vm.format_glitches(2, 1), "3 (drops 2 / underruns 1)")
        self.assertEqual(vm.format_level(-120), "silent")
        self.assertEqual(vm.selftest_status_text("recording", 0.5), "Recording... 50%")
        self.assertEqual(vm.format_spans([]), "No muted spans")
        self.assertEqual(vm.format_spans([(2.31, 3.1)]), "2.31-3.10 s")

    def test_language_follows_switch_without_new_objects(self):
        import i18n

        self.assertEqual(vm.state_text(snap()), "Active")
        i18n.set_language("ja")
        self.assertEqual(vm.state_text(snap()), "通過中")
        i18n.set_language("zh")
        self.assertEqual(vm.state_text(snap()), "通过中")


if __name__ == "__main__":
    unittest.main()
