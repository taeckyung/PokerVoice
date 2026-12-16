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
