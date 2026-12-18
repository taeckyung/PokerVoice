import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import types
import unittest

os.environ.setdefault("PYSTRAY_BACKEND", "dummy")

import common  # noqa: E402

try:
    import tkinter
except ImportError:  # pragma: no cover
    tkinter = None


def load_pyw():
    path = os.path.join(common.APP, "pokervoice_app.pyw")
    loader = importlib.machinery.SourceFileLoader("pokervoice_app", path)
    spec = importlib.util.spec_from_loader("pokervoice_app", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@unittest.skipUnless(tkinter, "tkinter not installed")
class ImportTests(unittest.TestCase):
    def test_gui_imports_without_creating_root(self):
        import gui

        self.assertTrue(hasattr(gui, "MainWindow"))
        self.assertIsNone(getattr(tkinter, "_default_root", None))

    def test_pyw_module_body(self):
        mod = load_pyw()
        self.assertTrue(callable(mod.main))
        self.assertIsNone(getattr(tkinter, "_default_root", None))

    def test_single_instance_guard(self):
        mod = load_pyw()
        first = mod.acquire_single_instance(0)
        self.assertIsNotNone(first)
        port = first.getsockname()[1]
        try:
            self.assertIsNone(mod.acquire_single_instance(port))
        finally:
            first.close()
        again = mod.acquire_single_instance(port)
        self.assertIsNotNone(again)
        again.close()

    def test_second_launch_shows_running_window(self):
        import threading

        mod = load_pyw()
        first = mod.acquire_single_instance(0)
        port = first.getsockname()[1]
        shown = threading.Event()
        mod.serve_single_instance(first, shown.set)
        try:
            self.assertTrue(mod.notify_running_instance(port))
            self.assertTrue(shown.wait(3))
            # an unrelated line must not trigger the handler
            shown.clear()
            import socket

            with socket.create_connection(("127.0.0.1", port), timeout=1) as c:
                c.sendall(b"hello\n")
            self.assertFalse(shown.wait(0.3))
        finally:
            first.close()

    def test_notify_fails_without_listener(self):
        mod = load_pyw()
        s = mod.acquire_single_instance(0)
        port = s.getsockname()[1]
        s.close()
        self.assertFalse(mod.notify_running_instance(port, timeout=0.5))

    def test_second_main_exits_without_window(self):
        import socket
        import threading

        mod = load_pyw()
        saved = (sys.excepthook, __import__("threading").excepthook)
        self.addCleanup(lambda: (setattr(sys, "excepthook", saved[0]), setattr(__import__("threading"), "excepthook", saved[1])))
        # case 1: a live first instance answers -> it is asked to show, this process creates no Tk root
        first = mod.acquire_single_instance(0)
        port = first.getsockname()[1]
        shown = threading.Event()
        mod.serve_single_instance(first, shown.set)
        mod.SINGLE_INSTANCE_PORT = port
        try:
            self.assertIsNone(mod.main([]))
            self.assertTrue(shown.wait(3))
            self.assertIsNone(getattr(tkinter, "_default_root", None))
        finally:
            first.close()
        # case 2: port is taken but nobody accepts -> connect fails, still exits quietly
        dead = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        dead.bind(("127.0.0.1", 0))  # bound, never listening: connect is refused
        mod.SINGLE_INSTANCE_PORT = dead.getsockname()[1]
        try:
            self.assertIsNone(mod.main([]))
            self.assertIsNone(getattr(tkinter, "_default_root", None))
        finally:
            dead.close()

    def test_exception_log_next_to_config(self):
        mod = load_pyw()
        d = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
        old = os.environ.get("POKERVOICE_CONFIG")
        os.environ["POKERVOICE_CONFIG"] = os.path.join(d, "config.json")
        try:
            try:
                raise RuntimeError("boom")
            except RuntimeError:
                mod.log_exception(*sys.exc_info())
            with open(os.path.join(d, "pokervoice.log"), encoding="utf-8") as f:
                self.assertIn("RuntimeError: boom", f.read())
        finally:
            if old is None:
                del os.environ["POKERVOICE_CONFIG"]
            else:
                os.environ["POKERVOICE_CONFIG"] = old


class TrayTests(unittest.TestCase):
    def test_tray_builds_and_updates_icon_only_on_change(self):
        import tray

        calls = []

        class Root:
            def after(self, ms, fn):
                calls.append(fn)

        t = tray.Tray(Root(), lambda: "open", lambda: "toggle", lambda: "bypass", lambda: "quit")
        img0 = t.icon.icon
        t.set_state("off", {"running": False, "bypass": False})
        self.assertIs(t.icon.icon, img0)  # same state: untouched
        t.set_state("pass", {"running": True, "bypass": False})
        img1 = t.icon.icon
        self.assertIsNot(img1, img0)
        t.set_state("pass", {"running": True, "bypass": False})
        self.assertIs(t.icon.icon, img1)
        t.set_state("muted", {"running": True, "bypass": False})
        self.assertEqual(img1.getpixel((32, 32))[:3], (0x2E, 0x9E, 0x4F))
        self.assertEqual(t.icon.icon.getpixel((32, 32))[:3], (0xD8, 0x3A, 0x3A))
        self.assertEqual(t.icon.icon.getpixel((0, 0))[3], 0)  # transparent corner
        # menu actions are marshalled through root.after
        t._open()
        t._toggle()
        t._bypass_click()
        t._quit()
        self.assertEqual([f() for f in calls], ["open", "toggle", "bypass", "quit"])

    def test_menu_refresh_only_when_running_or_bypass_changes(self):
        import tray

        class Root:
            def after(self, ms, fn):
                pass

        t = tray.Tray(Root(), None, None, None, None)
        refreshed = []
        t.icon.update_menu = lambda: refreshed.append(1)
        idle = {"running": False, "bypass": False}
        t.set_state("off", idle)
        t.set_state("off", idle)
        self.assertEqual(len(refreshed), 0)
        on = {"running": True, "bypass": False}
        t.set_state("pass", on)
        self.assertEqual(len(refreshed), 1)
        for _ in range(20):  # steady ticks, even with changing icon state: no menu refresh
            t.set_state("pass", on)
            t.set_state("muted", on)
            t.set_state("pass", on)
        self.assertEqual(len(refreshed), 1)
        t.set_state("bypass", {"running": True, "bypass": True})
        self.assertEqual(len(refreshed), 2)
        t.set_state("off", idle)
        self.assertEqual(len(refreshed), 3)

    def test_update_menu_error_is_swallowed(self):
        import tray

        class Root:
            def after(self, ms, fn):
                pass

        t = tray.Tray(Root(), None, None, None, None)

        def boom():
            raise RuntimeError("no backend")

        t.icon.update_menu = boom
        t.set_state("pass", {"running": True, "bypass": False})  # must not raise

    def test_menu_labels(self):
        import tray

        class Root:
            def after(self, ms, fn):
                pass

        common.use_language(self, "ko")
        t = tray.Tray(Root(), None, None, None, None)
        items = list(t.icon.menu.items)
        self.assertEqual([i.text if not callable(i._text) else i._text(i) for i in items], ["창 열기", "필터 켜기", "바이패스", "종료"])
        self.assertTrue(items[0].default)
        t.set_state("pass", {"running": True, "bypass": False})
        self.assertEqual(items[1]._text(items[1]), "필터 끄기")

    def test_menu_follows_language_and_refreshes(self):
        import i18n
        import tray

        class Root:
            def after(self, ms, fn):
                pass

        common.use_language(self, "en")
        t = tray.Tray(Root(), None, None, None, None)
        items = list(t.icon.menu.items)
        texts = lambda: [i._text(i) for i in items]  # noqa: E731
        self.assertEqual(texts(), ["Open window", "Start filter", "Bypass", "Quit"])
        calls = []
        t.icon.update_menu = lambda: calls.append(1)
        i18n.set_language("ja")
        t.refresh_language()
        self.assertEqual(texts(), [i18n.tr("tray.open"), i18n.tr("tray.on"), i18n.tr("tray.bypass"), i18n.tr("tray.quit")])
        self.assertEqual(texts()[0], "ウィンドウを開く")
        self.assertEqual(calls, [1])


class AutostartTests(unittest.TestCase):
    def test_noop_off_windows(self):
        import autostart

        if os.name != "nt":
            self.assertFalse(autostart.set_autostart(True))
            self.assertFalse(autostart.is_autostart())

    def test_command_format(self):
        import autostart

        cmd = autostart.build_command(r"C:\Py\pythonw.exe", r"C:\app\pokervoice_app.pyw")
        self.assertEqual(cmd, r'"C:\Py\pythonw.exe" "C:\app\pokervoice_app.pyw" --minimized')
        self.assertTrue(autostart.pythonw_path(os.path.join("x", "python.exe")).endswith("pythonw.exe"))

    def test_command_for_bundled_interpreter(self):
        import autostart

        install = r"C:\Users\x\AppData\Local\Programs\PokerVoice"
        pythonw = install + r"\python\pythonw.exe"
        script = install + r"\app\pokervoice_app.pyw"
        # bundled pythonw.exe is used as is (no venv, no python.exe rewrite)
        self.assertEqual(autostart.pythonw_path(pythonw), pythonw)
        self.assertEqual(autostart.build_command(autostart.pythonw_path(pythonw), script),
                         f'"{pythonw}" "{script}" --minimized')
        # the script path is derived from autostart.py's own folder, i.e. <install>\app in the bundled layout
        self.assertEqual(os.path.dirname(autostart.script_path()), os.path.dirname(os.path.abspath(autostart.__file__)))
        self.assertTrue(autostart.script_path().endswith("pokervoice_app.pyw"))

    def test_registry_calls_with_fake_winreg(self):
        import autostart

        store = {}

        class Key:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        fake = types.SimpleNamespace(
            HKEY_CURRENT_USER="HKCU", KEY_SET_VALUE=2, KEY_READ=1, REG_SZ=1,
            OpenKey=lambda root, path, res, access: Key(),
            SetValueEx=lambda key, name, res, typ, val: store.__setitem__(name, val),
            DeleteValue=lambda key, name: store.pop(name) if name in store else (_ for _ in ()).throw(FileNotFoundError()),
            QueryValueEx=lambda key, name: (store[name], 1) if name in store else (_ for _ in ()).throw(FileNotFoundError()),
        )
        old = (autostart._is_windows, autostart._winreg)
        autostart._is_windows, autostart._winreg = (lambda: True), (lambda: fake)
        try:
            self.assertTrue(autostart.set_autostart(True))
            self.assertIn("PokerVoice", store)
            self.assertTrue(store["PokerVoice"].endswith("--minimized"))
            self.assertTrue(autostart.is_autostart())
            self.assertFalse(autostart.set_autostart(False))
            self.assertFalse(autostart.is_autostart())
            autostart.set_autostart(False)  # removing twice is fine
        finally:
            autostart._is_windows, autostart._winreg = old


if __name__ == "__main__":
    unittest.main()
