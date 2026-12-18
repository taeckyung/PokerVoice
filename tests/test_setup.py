import base64
import io
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import unittest
import zipfile

os.environ.setdefault("PYSTRAY_BACKEND", "dummy")

import common  # noqa: E402

if common.ROOT not in sys.path:
    sys.path.insert(0, common.ROOT)

import setup_app  # noqa: E402
from test_imports import load_pyw  # noqa: E402

try:
    import tkinter
except ImportError:  # pragma: no cover
    tkinter = None


def make_zip(with_setup=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("readme.txt", "x")
        if with_setup:
            z.writestr("VBCABLE_Setup_x64.exe", b"MZ")
    return buf.getvalue()


class FakeEnv(setup_app.Env):
    """All side effects recorded; rooted in a temp dir."""

    def __init__(self, root, cable_initially=False, cable_appears=True, download_error=False,
                 elevated_rc=0, zip_bytes=None, lang="en"):
        self.root = root
        self.lang = lang
        self.cable = cable_initially
        self.cable_appears = cable_appears
        self.download_error = download_error
        self.elevated_rc = elevated_rc
        self.zip_bytes = zip_bytes if zip_bytes is not None else make_zip()
        self.calls = []
        self.hidden = []
        self.rename_fail_src = None
        self.running = False
        self.make_lnk = True  # the fake PowerShell really creates the .lnk files

    def ui_language(self):
        return self.lang

    def local_appdata(self):
        return os.path.join(self.root, "Local")

    def appdata(self):
        return os.path.join(self.root, "Roaming")

    def desktop_dir(self):
        return os.path.join(self.root, "Desktop")

    def start_menu_dir(self):
        return os.path.join(self.root, "StartMenu")

    def sleep(self, seconds):
        self.calls.append(("sleep", seconds))

    def rename(self, src, dst):
        if self.rename_fail_src and os.path.normpath(src) == os.path.normpath(self.rename_fail_src):
            raise PermissionError("in use")
        os.rename(src, dst)

    def run_hidden(self, args):
        self.hidden.append(args)
        if self.make_lnk and args and args[-1] != "":
            script = base64.b64decode(args[-1]).decode("utf-16-le")
            for lnk in re.findall(r"CreateShortcut\('((?:[^']|'')*)'\)", script):
                lnk = lnk.replace("''", "'")
                os.makedirs(os.path.dirname(lnk), exist_ok=True)
                open(lnk, "w").close()
        return 0, ""

    def run_detached(self, cmdline):
        self.calls.append(("detached", cmdline))

    def run_elevated_and_wait(self, exe, params):
        self.calls.append(("elevated", os.path.basename(exe), params, os.path.exists(exe)))
        if self.elevated_rc == setup_app.ELEVATION_DECLINED:
            return self.elevated_rc
        if self.cable_appears:
            self.cable = True
        return self.elevated_rc

    def download(self, url, dest):
        self.calls.append(("download", url))
        if self.download_error:
            raise OSError("no network")
        with open(dest, "wb") as f:
            f.write(self.zip_bytes)

    def cable_present(self):
        return self.cable

    def app_running(self):
        return self.running

    def request_app_quit(self):
        self.calls.append(("quit",))
        return True

    def launch_app(self, install_dir):
        self.calls.append(("launch", install_dir))

    def open_url(self, url):
        self.calls.append(("open_url", url))

    def set_autostart(self, install_dir, enabled):
        self.calls.append(("autostart", install_dir, enabled))
        return enabled

    def names(self, kind):
        return [c for c in self.calls if c[0] == kind]


def make_source(root, tag="v1"):
    src = os.path.join(root, "src")
    shutil.rmtree(src, ignore_errors=True)
    os.makedirs(os.path.join(src, "python"))
    os.makedirs(os.path.join(src, "app"))
    for rel, text in (("python/pythonw.exe", tag), ("app/pokervoice_app.pyw", tag), ("app/core.py", tag), ("setup_app.py", tag)):
        with open(os.path.join(src, *rel.split("/")), "w") as f:
            f.write(text)
    return src


def read(path):
    with open(path) as f:
        return f.read()


class SetupBase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.src = make_source(self.root)

    def run_install(self, env, report=None):
        return setup_app.install(env, self.src, report)


class InstallTests(SetupBase):
    def test_fresh_install_with_cable_present(self):
        env = FakeEnv(self.root, cable_initially=True)
        events = []
        ok, res = self.run_install(env, lambda *a: events.append(a))
        self.assertTrue(ok)
        d = env.install_dir()
        self.assertTrue(d.endswith(os.path.join("Programs", "PokerVoice")) or d.endswith("Programs\\PokerVoice"))
        for rel in ("python/pythonw.exe", "app/pokervoice_app.pyw", "app/core.py", "setup_app.py"):
            self.assertEqual(read(os.path.join(d, *rel.split("/"))), "v1")
        self.assertEqual([r[0] for r in res.values()], ["ok", "ok", "ok", "skipped", "ok"])
        self.assertEqual(list(res), [s for s, _ in setup_app.INSTALL_STEPS])
        self.assertEqual(env.names("download"), [])
        self.assertEqual(env.names("elevated"), [])
        self.assertEqual(env.names("launch"), [("launch", d)])
        self.assertEqual(env.names("quit"), [("quit",)])
        # every step reported running then a final status
        self.assertEqual([e[1] for e in events if e[0] == "copy_files"], ["running", "ok"])
        # shortcut script content
        self.assertEqual(len(env.hidden), 1)
        args = env.hidden[0]
        self.assertEqual(args[0], "powershell.exe")
        script = base64.b64decode(args[-1]).decode("utf-16-le")
        pythonw = os.path.join(d, "python", "pythonw.exe")
        self.assertEqual(script.count("CreateShortcut"), 3)
        self.assertIn(f"$s.TargetPath = '{pythonw}'", script)
        self.assertIn(f"""$s.Arguments = '"{os.path.join(d, 'app', 'pokervoice_app.pyw')}"'""", script)
        self.assertIn(f"$s.WorkingDirectory = '{os.path.join(d, 'app')}'", script)
        self.assertIn(f"""$s.Arguments = '"{os.path.join(d, 'setup_app.py')}" --uninstall'""", script)
        self.assertIn(os.path.join(env.start_menu_dir(), "PokerVoice.lnk"), script)
        self.assertIn(os.path.join(env.desktop_dir(), "PokerVoice.lnk"), script)
        self.assertIn(os.path.join(env.start_menu_dir(), "Uninstall PokerVoice.lnk"), script)

    def test_source_equals_install_dir_skips_copy(self):
        env = FakeEnv(self.root, cable_initially=True)
        d = env.install_dir()
        os.makedirs(d)
        with open(os.path.join(d, "marker"), "w") as f:
            f.write("m")
        ok, res = setup_app.install(env, d)
        self.assertTrue(ok)
        self.assertEqual(res["copy_files"][0], "skipped")
        self.assertEqual(read(os.path.join(d, "marker")), "m")

    def test_shortcut_failure_is_only_a_warning(self):
        env = FakeEnv(self.root, cable_initially=True)
        env.run_hidden = lambda args: (1, "boom")
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(res["shortcuts"][0], "warning")
        self.assertEqual(res["launch"][0], "ok")

    def test_upgrade_replaces_files_and_keeps_config(self):
        env = FakeEnv(self.root, cable_initially=True)
        self.run_install(env)
        d = env.install_dir()
        with open(os.path.join(d, "app", "stale.py"), "w") as f:
            f.write("stale")
        cfg = os.path.join(env.appdata(), "PokerVoice", "config.json")
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        with open(cfg, "w") as f:
            json.dump({"preset": "fast"}, f)
        make_source(self.root, "v2")
        # leftovers from an earlier failed run
        for suffix in (".new", ".old"):
            os.makedirs(os.path.join(d + suffix, "junk"))
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(read(os.path.join(d, "app", "core.py")), "v2")
        self.assertFalse(os.path.exists(os.path.join(d, "app", "stale.py")))
        self.assertFalse(os.path.exists(d + ".new"))
        self.assertFalse(os.path.exists(d + ".old"))
        self.assertEqual(json.load(open(cfg)), {"preset": "fast"})

    def test_rename_failure_fails_copy_and_stops(self):
        env = FakeEnv(self.root, cable_initially=True, lang="ko")
        self.run_install(env)
        d = env.install_dir()
        make_source(self.root, "v2")
        env.rename_fail_src = d
        env.calls.clear()
        env.hidden.clear()
        events = []
        ok, res = self.run_install(env, lambda *a: events.append(a))
        self.assertFalse(ok)
        self.assertEqual(res["copy_files"][0], "failed")
        self.assertIn("실행 중인 PokerVoice를 종료한 뒤 다시 실행하세요", res["copy_files"][1])
        self.assertEqual(list(res), ["stop_running", "copy_files"])
        self.assertEqual(env.hidden, [])
        self.assertEqual(env.names("launch"), [])
        self.assertEqual({e[0] for e in events}, {"stop_running", "copy_files"})
        self.assertEqual(read(os.path.join(d, "app", "core.py")), "v1")  # old install untouched
        self.assertFalse(os.path.exists(d + ".new"))

    def test_stop_running_warns_when_app_stays_up(self):
        env = FakeEnv(self.root, cable_initially=True)
        env.running = True
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(res["stop_running"][0], "warning")
        self.assertEqual(len(env.names("sleep")), setup_app.STOP_WAIT_POLLS)


class VbCableTests(SetupBase):
    def test_cable_missing_installs_and_launches(self):
        env = FakeEnv(self.root)
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(res["vbcable"][0], "ok")
        self.assertEqual(env.names("download"), [("download", setup_app.VBCABLE_URLS[0])])
        self.assertEqual(env.names("elevated"), [("elevated", "VBCABLE_Setup_x64.exe", "-i -h", True)])
        self.assertEqual(res["launch"][0], "ok")
        self.assertEqual(len(env.names("launch")), 1)
        self.assertEqual(env.names("open_url"), [])

    def test_device_never_appears_gives_reboot(self):
        env = FakeEnv(self.root, cable_appears=False, lang="ko")
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(res["vbcable"], ("reboot", "재부팅 후 PokerVoice를 실행하세요"))
        self.assertEqual(res["launch"][0], "skipped")
        self.assertEqual(env.names("launch"), [])
        self.assertGreaterEqual(len(env.names("sleep")), setup_app.CABLE_WAIT_POLLS)

    def test_download_error_gives_manual_and_opens_page(self):
        env = FakeEnv(self.root, download_error=True)
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(res["vbcable"][0], "manual")
        self.assertEqual(env.names("open_url"), [("open_url", setup_app.VBCABLE_PAGE)])
        self.assertEqual(env.names("elevated"), [])
        self.assertEqual(env.names("launch"), [])

    def test_uac_declined_gives_manual(self):
        env = FakeEnv(self.root, elevated_rc=setup_app.ELEVATION_DECLINED)
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(res["vbcable"][0], "manual")
        self.assertEqual(env.names("launch"), [])

    def test_zip_without_installer_gives_manual(self):
        env = FakeEnv(self.root, zip_bytes=make_zip(with_setup=False))
        ok, res = self.run_install(env)
        self.assertEqual(res["vbcable"][0], "manual")
        self.assertEqual(env.names("elevated"), [])

    def test_second_url_is_tried_after_first_fails(self):
        env = FakeEnv(self.root)
        urls = ["http://bad.example/a.zip", "http://good.example/b.zip"]
        old = setup_app.VBCABLE_URLS
        setup_app.VBCABLE_URLS = urls
        self.addCleanup(setattr, setup_app, "VBCABLE_URLS", old)
        orig = env.download

        def download(url, dest):
            if "bad" in url:
                env.calls.append(("download", url))
                raise OSError("404")
            orig(url, dest)

        env.download = download
        ok, res = self.run_install(env)
        self.assertEqual(res["vbcable"][0], "ok")
        self.assertEqual([c[1] for c in env.names("download")], urls)


class HelperTests(unittest.TestCase):
    def test_shortcut_script_escapes_quote_and_unicode(self):
        lnk = "C:\\Users\\O'Brien 이택경\\Desktop\\PokerVoice.lnk"
        script = setup_app.shortcut_script([(lnk, "C:\\a'b\\pythonw.exe", '"C:\\a\'b\\x.pyw"', "C:\\a'b")])
        self.assertIn("CreateShortcut('C:\\Users\\O''Brien 이택경\\Desktop\\PokerVoice.lnk')", script)
        self.assertIn("$s.TargetPath = 'C:\\a''b\\pythonw.exe'", script)
        self.assertIn("""$s.Arguments = '"C:\\a''b\\x.pyw"'""", script)
        self.assertIn("$s.WorkingDirectory = 'C:\\a''b'", script)
        enc = setup_app.powershell_args(script)[-1]
        self.assertEqual(base64.b64decode(enc).decode("utf-16-le"), script)

    def test_delayed_delete_command(self):
        cmd = setup_app.delayed_delete_command("C:\\Users\\a b\\PokerVoice")
        self.assertTrue(cmd.startswith("cmd.exe /d /s /c "))
        self.assertIn("ping -n 3 127.0.0.1", cmd)
        self.assertIn('rmdir /s /q "C:\\Users\\a b\\PokerVoice"', cmd)

    def test_final_message_install(self):
        ok_res = {"vbcable": ("ok", "x"), "launch": ("ok", "y")}
        text = "\n".join(setup_app.final_message("install", True, ok_res, "ko"))
        self.assertIn("Discord 음성 설정에서 입력 장치를 CABLE Output으로 바꾸세요.", text)
        self.assertIn("기본 소리 장치", text)
        reboot = "\n".join(setup_app.final_message("install", True, {"vbcable": ("reboot", "재부팅 후 PokerVoice를 실행하세요")}, "ko"))
        self.assertIn("재부팅 후", reboot)
        english = "\n".join(setup_app.final_message("install", True, ok_res))
        self.assertIn("CABLE Output", english)
        self.assertIn("Setup is complete.", english)


class UninstallTests(SetupBase):
    def test_uninstall(self):
        env = FakeEnv(self.root, cable_initially=True, lang="ko")
        self.run_install(env)
        d = env.install_dir()
        cfg = os.path.join(env.appdata(), "PokerVoice", "config.json")
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        with open(cfg, "w") as f:
            f.write("{}")
        lnks = [i[0] for i in setup_app.shortcut_items(d, env.start_menu_dir(), env.desktop_dir())]
        for l in lnks:  # the fake PowerShell does not create them
            os.makedirs(os.path.dirname(l), exist_ok=True)
            open(l, "w").close()
        env.calls.clear()
        ok, res = setup_app.uninstall(env)
        self.assertTrue(ok)
        self.assertEqual(env.names("quit"), [("quit",)])
        self.assertEqual(env.names("autostart"), [("autostart", d, False)])
        self.assertFalse(any(os.path.exists(l) for l in lnks))
        self.assertEqual(env.names("detached"), [("detached", setup_app.delayed_delete_command(d))])
        self.assertTrue(os.path.exists(d))  # deletion is delegated to the detached command
        self.assertEqual(read(cfg), "{}")
        self.assertIn("남겨 두었습니다", "\n".join(setup_app.final_message("uninstall", ok, res, "ko")))

    def test_silent_main_exit_codes_and_log(self):
        env = FakeEnv(self.root, cable_initially=True)
        saved = (sys.excepthook, threading.excepthook)
        self.addCleanup(lambda: (setattr(sys, "excepthook", saved[0]), setattr(threading, "excepthook", saved[1])))
        self.assertEqual(setup_app.main(["--silent"], env=env, source_dir=self.src), 0)
        log = read(os.path.join(env.appdata(), "PokerVoice", "setup.log"))
        self.assertIn("step copy_files: ok", log)
        env.rename_fail_src = env.install_dir()
        make_source(self.root, "v2")
        self.assertEqual(setup_app.main(["--silent"], env=env, source_dir=self.src), 1)
        self.assertIn("step copy_files: failed", read(os.path.join(env.appdata(), "PokerVoice", "setup.log")))
        env.rename_fail_src = None
        self.assertEqual(setup_app.main(["--silent", "--uninstall"], env=env, source_dir=self.src), 0)


class ReviewRound2Tests(SetupBase):
    def test_run_detached_uses_temp_dir_as_cwd(self):
        from unittest import mock

        d = os.path.join(self.root, "cwd-probe")
        os.makedirs(d)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(d)  # like the uninstall shortcut: cwd is the (to be deleted) install dir
        with mock.patch.object(setup_app.subprocess, "Popen") as popen:
            setup_app.Env().run_detached("cmd.exe /c exit")
        self.assertEqual(popen.call_args.kwargs["cwd"], tempfile.gettempdir())
        self.assertNotEqual(os.path.realpath(popen.call_args.kwargs["cwd"]), os.path.realpath(d))

    def test_missing_lnk_is_a_warning_and_logged(self):
        env = FakeEnv(self.root, cable_initially=True, lang="ko")
        env.make_lnk = False  # PowerShell "succeeds" (rc 0) but creates nothing
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(res["shortcuts"][0], "warning")
        self.assertIn("바로가기를 만들지 못했습니다", res["shortcuts"][1])
        log = read(os.path.join(env.appdata(), "PokerVoice", "setup.log"))
        self.assertIn("missing=", log)
        self.assertIn("Uninstall PokerVoice.lnk", log)
        self.assertEqual(res["launch"][0], "ok")

    def test_one_missing_lnk_is_enough_for_warning(self):
        env = FakeEnv(self.root, cable_initially=True)
        real = env.run_hidden

        def partial(args):
            real(args)
            os.remove(os.path.join(env.desktop_dir(), "PokerVoice.lnk"))
            return 0, ""

        env.run_hidden = partial
        ok, res = self.run_install(env)
        self.assertEqual(res["shortcuts"][0], "warning")

    def test_stop_message_depends_on_prior_state(self):
        env = FakeEnv(self.root, cable_initially=True, lang="ko")
        _ok, res = self.run_install(env)
        self.assertEqual(res["stop_running"], ("ok", "실행 중인 앱이 없습니다."))
        env2 = FakeEnv(self.root, cable_initially=True, lang="ko")
        states = iter([True, False])  # running before the request, gone afterwards
        env2.app_running = lambda: next(states, False)
        _ok, res = self.run_install(env2)
        self.assertEqual(res["stop_running"], ("ok", "실행 중이던 PokerVoice를 종료했습니다."))

    def test_installer_exit_code_in_reboot_message(self):
        env = FakeEnv(self.root, cable_appears=False, elevated_rc=3, lang="ko")
        ok, res = self.run_install(env)
        self.assertTrue(ok)
        self.assertEqual(res["vbcable"], ("reboot", "재부팅 후 PokerVoice를 실행하세요 (설치 프로그램 종료 코드 3)"))
        # setup.log stays English whatever the UI language is
        self.assertIn("installer exit code 3", read(os.path.join(env.appdata(), "PokerVoice", "setup.log")))
        self.assertEqual(env.names("launch"), [])

    def test_nonzero_exit_but_device_visible_stays_ok(self):
        env = FakeEnv(self.root, cable_appears=True, elevated_rc=3010)
        _ok, res = self.run_install(env)
        self.assertEqual(res["vbcable"][0], "ok")


class LanguageTests(SetupBase):
    def test_language_from_windows_ui_language_id(self):
        cases = {0x0412: "ko", 0x0804: "zh", 0x0404: "zh", 0x0411: "ja", 0x0409: "en", 0x0809: "en", 0x0C0A: "en", 0x0407: "en"}
        for langid, expected in cases.items():
            with self.subTest(langid=hex(langid)):
                self.assertEqual(setup_app.language_from_langid(langid), expected)

    def test_env_falls_back_to_english_off_windows(self):
        if os.name != "nt":
            self.assertEqual(setup_app.Env().ui_language(), "en")

    def test_messages_follow_the_injected_language(self):
        expected = {
            "en": "Closed the running PokerVoice.",
            "ko": "실행 중이던 PokerVoice를 종료했습니다.",
            "zh": "已关闭正在运行的 PokerVoice。",
            "ja": "実行中の PokerVoice を終了しました。",
        }
        for lang, text in expected.items():
            with self.subTest(lang=lang):
                env = FakeEnv(self.root, cable_initially=True, lang=lang)
                states = iter([True, False])
                env.app_running = lambda: next(states, False)
                _ok, res = self.run_install(env)
                self.assertEqual(res["stop_running"], ("ok", text))
                self.assertEqual(setup_app.t(lang, "step.copy_files"), setup_app.TEXTS[lang]["step.copy_files"])

    def test_log_lines_stay_english(self):
        env = FakeEnv(self.root, cable_initially=True, lang="ja")
        self.run_install(env)
        log = read(os.path.join(env.appdata(), "PokerVoice", "setup.log"))
        self.assertIn("step copy_files: ok Files copied.", log)
        self.assertNotRegex(log, "[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")

    def test_tables_have_identical_keys_and_placeholders(self):
        import string

        def names(text):
            return sorted(n for _l, n, _s, _c in string.Formatter().parse(text) if n is not None)

        ref = setup_app.TEXTS["en"]
        for lang in setup_app.LANGUAGES:
            with self.subTest(lang=lang):
                self.assertEqual(set(setup_app.TEXTS[lang]), set(ref))
                for key in ref:
                    self.assertEqual(names(setup_app.TEXTS[lang][key]), names(ref[key]), key)
        for _sid, key in setup_app.INSTALL_STEPS + setup_app.UNINSTALL_STEPS:
            self.assertIn(key, ref)
        for key in setup_app.STATE_KEYS.values():
            self.assertIn(key, ref)

    def test_fresh_install_writes_language_into_config_only_without_one(self):
        env = FakeEnv(self.root, cable_initially=True, lang="ko")
        cfg = os.path.join(env.appdata(), "PokerVoice", "config.json")
        self.assertFalse(os.path.exists(cfg))
        self.run_install(env)
        self.assertEqual(json.loads(read(cfg)), {"language": "ko"})
        # the config the app loads from it
        import config as app_config

        self.assertEqual(app_config.load(cfg).language, "ko")
        # an existing file is never touched, whatever the installer language
        with open(cfg, "w") as f:
            json.dump({"preset": "fast"}, f)
        env.lang = "ja"
        make_source(self.root, "v2")
        self.run_install(env)
        self.assertEqual(json.loads(read(cfg)), {"preset": "fast"})

    def test_uninstall_shortcut_name_is_the_same_in_every_language(self):
        for lang in setup_app.LANGUAGES:
            env = FakeEnv(self.root, cable_initially=True, lang=lang)
            names = [os.path.basename(i[0]) for i in setup_app.shortcut_items("C:\\x", env.start_menu_dir(), env.desktop_dir())]
            self.assertIn("Uninstall PokerVoice.lnk", names)

    def test_old_uninstall_shortcut_is_removed_on_install_and_uninstall(self):
        for action in ("install", "uninstall"):
            with self.subTest(action=action):
                env = FakeEnv(self.root, cable_initially=True)
                old = os.path.join(env.start_menu_dir(), "PokerVoice 제거.lnk")
                os.makedirs(os.path.dirname(old), exist_ok=True)
                open(old, "w").close()
                if action == "install":
                    ok, _res = self.run_install(env)
                else:
                    ok, _res = setup_app.uninstall(env)
                self.assertTrue(ok)
                self.assertFalse(os.path.exists(old))
        # nothing to remove is not an error
        env = FakeEnv(self.root, cable_initially=True)
        ok, _res = setup_app.uninstall(env)
        self.assertTrue(ok)


class QuitSocketTests(unittest.TestCase):
    def test_quit_and_show_over_socket(self):
        mod = load_pyw()
        first = mod.acquire_single_instance(0)
        port = first.getsockname()[1]
        shown, quit_ = threading.Event(), threading.Event()
        mod.serve_single_instance(first, shown.set, quit_.set)
        try:
            self.assertTrue(mod.notify_running_instance(port))
            self.assertTrue(shown.wait(3))
            self.assertFalse(quit_.is_set())
            shown.clear()
            self.assertTrue(mod.request_quit(port, 1.0))
            self.assertTrue(quit_.wait(3))
            self.assertFalse(shown.is_set())
        finally:
            first.close()

    def test_quit_ignored_without_handler_and_no_listener(self):
        mod = load_pyw()
        first = mod.acquire_single_instance(0)
        port = first.getsockname()[1]
        shown = threading.Event()
        mod.serve_single_instance(first, shown.set)
        try:
            self.assertTrue(mod.request_quit(port))
            self.assertFalse(shown.wait(0.3))
        finally:
            first.close()
        # a port nobody listens on (a closed socket with a thread still blocked in accept() may keep answering on Linux)
        idle = mod.acquire_single_instance(0)
        idle_port = idle.getsockname()[1]
        idle.close()
        self.assertFalse(mod.request_quit(idle_port, 0.5))

    def test_env_request_app_quit_reaches_listener(self):
        mod = load_pyw()
        first = mod.acquire_single_instance(0)
        port = first.getsockname()[1]
        quit_ = threading.Event()
        mod.serve_single_instance(first, lambda: None, quit_.set)
        old = setup_app.APP_PORT
        setup_app.APP_PORT = port
        try:
            env = setup_app.Env()
            self.assertTrue(env.app_running())
            self.assertTrue(env.request_app_quit())
            self.assertTrue(quit_.wait(3))
        finally:
            setup_app.APP_PORT = old
            first.close()
        idle = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        idle.bind(("127.0.0.1", 0))
        idle_port = idle.getsockname()[1]
        idle.close()
        setup_app.APP_PORT = idle_port
        try:
            self.assertFalse(setup_app.Env().app_running())
        finally:
            setup_app.APP_PORT = old


@unittest.skipUnless(tkinter and os.environ.get("DISPLAY"), "needs a display")
class UiTests(SetupBase):
    def test_run_ui_completes_with_all_steps_done(self):
        env = FakeEnv(self.root)  # cable missing -> installed by the fake -> all five steps 'ok'
        out = setup_app.run_ui(env, "install", self.src, auto_close_ms=100)
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["states"], {s: "ok" for s, _ in setup_app.INSTALL_STEPS})
        self.assertTrue(out["ok"])
        self.assertIn("CABLE Output", out["final"])
        self.assertEqual(len(env.names("launch")), 1)

    def test_run_ui_uninstall(self):
        env = FakeEnv(self.root, cable_initially=True)
        out = setup_app.run_ui(env, "uninstall", auto_close_ms=100)
        self.assertEqual(out["errors"], [])
        self.assertEqual(set(out["states"].values()), {"ok"})


if __name__ == "__main__":
    unittest.main()
