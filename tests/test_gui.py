import os
import time
import unittest

import common
import gui
from fake_sd import make_fake_sd


class FakeRoot:
    def __init__(self):
        self.after_calls = []
        self.reported = []
        self.report_callback_exception = lambda t, e, tb: self.reported.append((t, str(e)))

    def after(self, ms, fn):
        self.after_calls.append((ms, fn))


def bare_window(root, update):
    """A MainWindow without any widgets: just enough state to exercise the guarded tick."""
    w = object.__new__(gui.MainWindow)
    w.root = root
    w._reporter = gui.OnceReporter(w._sink)
    w._update = update
    return w


class GuardedTickTests(unittest.TestCase):
    def test_reschedules_after_exception_and_reports_once_per_message(self):
        root = FakeRoot()
        msgs = ["a", "a", "a", "b", "a"]
        calls = []

        def update():
            m = msgs[len(calls)]
            calls.append(m)
            raise RuntimeError(m)

        w = bare_window(root, update)
        for _ in msgs:
            w._tick()
        self.assertEqual(len(root.after_calls), len(msgs))  # rescheduled every time
        self.assertTrue(all(ms == gui.REFRESH_MS for ms, _ in root.after_calls))
        self.assertEqual([m for _t, m in root.reported], ["a", "b"])

    def test_clean_tick_reschedules_without_report(self):
        root = FakeRoot()
        w = bare_window(root, lambda: None)
        w._tick()
        self.assertEqual(len(root.after_calls), 1)
        self.assertEqual(root.reported, [])

    def test_failing_reporter_does_not_stop_loop(self):
        root = FakeRoot()
        root.report_callback_exception = lambda *a: 1 / 0
        w = bare_window(root, lambda: 1 / 0)
        w._tick()
        self.assertEqual(len(root.after_calls), 1)


@unittest.skipUnless(os.environ.get("DISPLAY"), "needs a (virtual) X display")
class WindowTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        from config import Config
        from engine import Engine

        common.use_language(self, "en")
        self.tk = tk
        self.sd = make_fake_sd(waveform=common.load_demo(), realtime=True)
        self.cfg = Config(preset="fast")
        self.engine = Engine(common.MODEL, self.cfg, sd=self.sd)
        self.engine.start()
        self.root = tk.Tk()
        self.errors = []
        self.root.report_callback_exception = lambda *a: self.errors.append(a)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.engine.stop()
        if getattr(self, "win", None) is not None:
            self.win.close()
        try:
            self.root.destroy()
        except self.tk.TclError:
            pass

    def pump(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.root.update()
            time.sleep(0.01)

    def test_builds_runs_and_fits(self):
        states = []
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: None, self.root.destroy, on_state=lambda k, s: states.append(k))
        self.pump(1.0)
        self.assertEqual(self.errors, [])
        self.assertGreater(len(states), 5)
        self.assertLessEqual(self.root.winfo_height(), 640)
        self.assertLessEqual(self.root.winfo_width(), 460)
        self.assertEqual(len(win.notebook.tabs()), 3)
        for i in range(3):  # every tab fits too
            win.notebook.select(i)
            self.pump(0.1)
            self.assertLessEqual(self.root.winfo_height(), 640)
        self.assertEqual(self.errors, [])

    def test_error_state_uses_short_header_and_two_line_label(self):
        from engine import Engine
        from fake_sd import DEFAULT_HOSTAPIS

        common.use_language(self, "ko")  # the assertions below are the Korean wording
        self.engine.stop()
        hostapis = [dict(h) for h in DEFAULT_HOSTAPIS]
        hostapis[1]["default_input_device"] = -1  # no default microphone
        sd = make_fake_sd(hostapis=hostapis)
        engine = Engine(common.MODEL, self.cfg, sd=sd)
        self.addCleanup(engine.stop)
        engine.start()
        self.assertIn("기본 마이크(입력) 장치를 찾을 수 없습니다", engine.error)
        win = self.win = gui.MainWindow(self.root, engine, self.cfg, lambda: None, self.root.destroy)
        self.pump(0.3)
        self.assertEqual(self.errors, [])
        self.assertEqual(win.state_var.get(), "오류")
        self.assertTrue(win.error_label.winfo_ismapped())
        self.assertEqual(win.error_label.cget("text"), engine.error)
        # error text is normal size, not the 14 pt bold header font
        self.assertNotEqual(self.tk_font_size(win.error_label), 14)
        # at most 2 text lines tall; power button and notebook stay at their usual place (header + 2 lines)
        import tkinter.font as tkfont

        line = tkfont.Font(root=self.root, font=win.error_label.cget("font")).metrics("linespace")
        self.assertLessEqual(win.error_label.winfo_height(), 2 * line + 2 * int(win.error_label.cget("pady") or 0) + 8)
        self.assertLessEqual(win.power_btn.winfo_y() + win.power_btn.winfo_height(), win.error_label.winfo_y() + 2)
        self.assertLessEqual(win.error_label.winfo_y() + win.error_label.winfo_height(), win.notebook.winfo_y())
        self.assertLessEqual(self.root.winfo_height(), 640)
        self.assertLessEqual(self.root.winfo_width(), 460)
        for i in range(3):
            win.notebook.select(i)
            self.pump(0.1)
            self.assertLessEqual(self.root.winfo_height(), 640)
        # fixing the error hides the label again
        self.cfg.input_device = None
        sd2 = make_fake_sd()
        engine._sd = sd2
        engine.restart()
        self.pump(0.3)
        self.assertEqual(engine.error, None)
        self.assertFalse(win.error_label.winfo_ismapped())
        self.assertEqual(win.state_var.get(), "통과 중")
        self.assertEqual(self.errors, [])

    def test_language_switch_at_runtime_keeps_engine_tab_and_results(self):
        import i18n
        from i18n import tr

        saved, changed = [], []
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: saved.append(self.cfg.language),
                                        self.root.destroy, on_language=lambda: changed.append(i18n.get_language()))
        self.pump(1.5)
        win.notebook.select(1)
        win._spans = [(1.0, 2.5)]  # a finished self-test
        win._render_spans()
        self.assertEqual(win.notebook.tab(0, "text"), "Status")
        streams = list(self.engine._streams)
        mutes_before = self.engine.snapshot()["mutes"]
        for code in ("ko", "zh", "ja", "en"):
            win.lang_var.set(i18n.LANGUAGES[code])
            win.on_language_selected()
            self.assertEqual(self.cfg.language, code)
            self.assertEqual(i18n.get_language(), code)
            self.assertEqual([win.notebook.tab(i, "text") for i in range(3)],
                             [tr("tab.status"), tr("tab.selftest"), tr("tab.settings")])
            self.assertEqual(win.notebook.index("current"), 1)  # tab kept
            self.assertEqual(win.spans_var.get(), tr("spans.label", spans=tr("fmt.span", start=1.0, end=2.5)))
            self.assertEqual(win.rec_btn.cget("text"), tr("selftest.record"))
            self.assertEqual(win.preset_desc.cget("text"), tr("preset.desc.fast"))
            self.pump(0.15)
            self.assertIn(win.state_var.get(), (tr("state.pass"), tr("state.muted")))
        self.assertEqual(saved, ["ko", "zh", "ja", "en"])
        self.assertEqual(changed, ["ko", "zh", "ja", "en"])
        self.assertEqual(win.notebook.tab(0, "text"), "Status")
        self.assertTrue(self.engine.running)
        self.assertEqual(list(self.engine._streams), streams)  # no restart
        self.assertGreaterEqual(self.engine.snapshot()["mutes"], mutes_before)  # counters not reset
        self.assertEqual(self.errors, [])

    def test_selecting_current_language_changes_nothing(self):
        saved = []
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: saved.append(1), self.root.destroy)
        win.lang_var.set("English")
        win.on_language_selected()
        self.assertEqual(saved, [])

    def test_window_size_limit_for_each_language_and_tab(self):
        import i18n

        for code in i18n.LANGUAGES:
            with self.subTest(lang=code):
                common.use_language(self, code)
                root = self.tk.Tk()
                root.report_callback_exception = lambda *a: self.errors.append(a)
                win = gui.MainWindow(root, self.engine, self.cfg, lambda: None, root.destroy)
                try:
                    for i in range(3):
                        win.notebook.select(i)
                        end = time.time() + 0.15
                        while time.time() < end:
                            root.update()
                            time.sleep(0.01)
                        root.update_idletasks()
                        self.assertLessEqual(root.winfo_width(), 480)
                        self.assertLessEqual(root.winfo_height(), 640)
                finally:
                    win.close()
                    root.destroy()
        self.assertEqual(self.errors, [])

    def test_window_width_is_identical_in_every_language_and_tab(self):
        import i18n

        widths = {}
        for code in i18n.LANGUAGES:
            common.use_language(self, code)
            root = self.tk.Tk()
            root.report_callback_exception = lambda *a: self.errors.append(a)
            win = gui.MainWindow(root, self.engine, self.cfg, lambda: None, root.destroy)
            try:
                for i in range(3):
                    win.notebook.select(i)
                    root.update()
                    widths[(code, i)] = root.winfo_width()
            finally:
                win.close()
                root.destroy()
        self.assertEqual(set(widths.values()), {gui.WINDOW_WIDTH}, widths)
        self.assertEqual(self.errors, [])

    def test_width_stays_fixed_when_a_label_is_far_too_long(self):
        import i18n

        long_text = "W" * 80
        saved = {k: i18n.STRINGS["ja"][k] for k in ("settings.monitor", "settings.bypass", "preset.safe", "selftest.record")}
        self.addCleanup(i18n.STRINGS["ja"].update, saved)
        i18n.STRINGS["ja"].update({k: long_text for k in saved})
        common.use_language(self, "ja")
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: None, self.root.destroy)
        for i in range(3):
            win.notebook.select(i)
            self.pump(0.15)
            self.assertEqual(self.root.winfo_width(), gui.WINDOW_WIDTH)

    def test_no_scrollbar_and_events_listbox_scrolls_with_wheel(self):
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: None, self.root.destroy)

        def classes(w):
            yield w.winfo_class()
            for c in w.winfo_children():
                yield from classes(c)

        self.assertNotIn("TScrollbar", set(classes(self.root)))
        self.assertNotIn("Scrollbar", set(classes(self.root)))
        for i in range(10):
            win.events_box.insert("end", f"line {i}")
        self.assertEqual(int(win.events_box.cget("height")), 3)

    def test_checkbutton_indicator_is_visible_when_unchecked(self):
        from tkinter import ttk

        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: None, self.root.destroy)
        st = ttk.Style(self.root)
        for kind in ("Card.TCheckbutton", "Card.TRadiobutton"):
            self.assertEqual(str(st.lookup(kind, "upperbordercolor")), gui.BORDER_STRONG)
            self.assertEqual(str(st.lookup(kind, "lowerbordercolor")), gui.BORDER_STRONG)
            self.assertEqual(str(st.lookup(kind, "indicatorbackground", ["selected"])), gui.PASS)
            self.assertEqual(str(st.lookup(kind, "indicatorforeground", ["selected"])), gui.ON_ACCENT)
        # the unchecked border is clearly lighter than the card
        self.assertGreater(int(gui.BORDER_STRONG[1:3], 16), int(gui.CARD[1:3], 16) + 0x30)

    def test_power_button_is_green_only_for_start(self):
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: None, self.root.destroy)
        self.pump(0.3)  # engine running
        self.assertEqual(win.power_btn.cget("text"), "Stop")
        self.assertEqual(win.power_btn._fill, gui.CARD2)
        self.assertEqual(win.power_btn._outline, gui.BORDER_STRONG)
        self.assertNotEqual(win.power_btn._fill, gui.PASS)
        win.toggle_power()
        self.pump(0.3)
        self.assertEqual(win.power_btn.cget("text"), "Start")
        self.assertEqual(win.power_btn._fill, gui.PASS)
        self.assertIsNone(win.power_btn._outline)

    def test_refresh_and_quit_share_the_right_edge(self):
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: None, self.root.destroy)
        win.notebook.select(2)
        self.pump(0.3)

        def right(widget):
            return widget.winfo_rootx() + widget.winfo_width()

        buttons = [w for w in self.all_widgets(win.tab_settings) if w.winfo_class() == "TButton"]
        self.assertEqual(len(buttons), 2)
        self.assertEqual(right(buttons[0]), right(buttons[1]))
        for box in win.dev_boxes.values():
            self.assertEqual(right(box), right(buttons[0]))

    def all_widgets(self, w):
        out = [w]
        for c in w.winfo_children():
            out += self.all_widgets(c)
        return out

    def test_window_keeps_its_public_surface(self):
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: None, self.root.destroy)
        for name in ("show", "hide", "close", "notebook", "tab_status", "tab_selftest", "tab_settings", "preset_var", "on_preset",
                     "on_record", "on_play", "spans_var", "test_var", "monitor_var", "toggle_power", "refresh_devices"):
            self.assertTrue(hasattr(win, name), name)

    def tk_font_size(self, widget):
        import tkinter.font as tkfont

        return abs(int(tkfont.Font(root=self.root, font=widget.cget("font")).actual("size")))

    def test_refresh_survives_a_failing_snapshot(self):
        win = self.win = gui.MainWindow(self.root, self.engine, self.cfg, lambda: None, self.root.destroy)
        real = self.engine.snapshot
        calls = {"n": 0, "bad": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] <= 10:
                calls["bad"] += 1
                raise RuntimeError("same message every time")
            return real()

        self.engine.snapshot = flaky
        self.pump(0.8)
        self.assertGreater(calls["n"], 10)  # loop kept running past the failures
        self.assertEqual(calls["bad"], 10)
        self.assertEqual(len(self.errors), 1)  # one report for the repeated message
        self.assertIsNotNone(win)


if __name__ == "__main__":
    unittest.main()
