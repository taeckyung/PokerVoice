"""PokerVoice all-in-one installer logic.

Runs from the self-extracted temp folder (python\\pythonw.exe setup_app.py) and installs the tree next to it into
%LOCALAPPDATA%\\Programs\\PokerVoice. Every side effect lives in `Env`, so tests run on Linux with a fake Env.
Only stdlib modules are imported at module level; `sounddevice` is imported lazily inside Env.cable_present.
"""
import base64
import datetime
import os
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import traceback
import urllib.request
import zipfile

APP_NAME = "PokerVoice"
INSTALL_SUBDIR = r"Programs\PokerVoice"
VBCABLE_URLS = ["https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip"]
VBCABLE_PAGE = "https://vb-audio.com/Cable/"
VBCABLE_SETUP_EXE = "VBCABLE_Setup_x64.exe"
VBCABLE_ARGS = "-i -h"

# Same port as SINGLE_INSTANCE_PORT in app/pokervoice_app.pyw (duplicated: that file is not importable here).
APP_PORT = 47653
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE = "PokerVoice"

ELEVATION_DECLINED = -1  # user pressed "No" on the UAC prompt
ELEVATION_FAILED = -2  # the elevated process could not be started for another reason

STOP_WAIT_POLLS = 10  # x 0.5 s = 5 s
CABLE_WAIT_POLLS = 30  # x 0.5 s = 15 s
POLL_INTERVAL = 0.5

INSTALL_STEPS = [
    ("stop_running", "실행 중인 앱 종료"),
    ("copy_files", "파일 복사"),
    ("shortcuts", "바로가기 만들기"),
    ("vbcable", "가상 오디오 케이블(VB-Cable)"),
    ("launch", "PokerVoice 실행"),
]
UNINSTALL_STEPS = [
    ("stop_running", "실행 중인 앱 종료"),
    ("autostart", "자동 시작 해제"),
    ("shortcuts", "바로가기 삭제"),
    ("files", "설치 폴더 삭제"),
]
STATE_TEXT = {
    "pending": "대기",
    "running": "진행 중",
    "ok": "완료",
    "skipped": "건너뜀",
    "warning": "확인 필요",
    "reboot": "확인 필요",
    "manual": "확인 필요",
    "failed": "실패",
}

MSG_IN_USE = "실행 중인 PokerVoice를 종료한 뒤 다시 실행하세요"
MSG_DISCORD = "Discord 음성 설정에서 입력 장치를 CABLE Output으로 바꾸세요."
MSG_DEFAULT_DEVICE = "드라이버를 설치하면 Windows 기본 소리 장치가 CABLE로 바뀌었을 수 있습니다. 소리 설정에서 확인하세요."
MSG_KEPT = "VB-Cable과 사용자 설정(%APPDATA%\\PokerVoice)은 그대로 남겨 두었습니다."


# --------------------------------------------------------------------------- pure helpers


def ps_quote(text):
    """Single-quoted PowerShell string literal."""
    return "'" + str(text).replace("'", "''") + "'"


def shortcut_script(items):
    """PowerShell text creating one .lnk per item: (lnk_path, target, arguments, working_dir)."""
    lines = ["$ErrorActionPreference = 'Stop'", "$ws = New-Object -ComObject WScript.Shell"]
    for lnk, target, args, workdir in items:
        lines += [
            f"$s = $ws.CreateShortcut({ps_quote(lnk)})",
            f"$s.TargetPath = {ps_quote(target)}",
            f"$s.Arguments = {ps_quote(args)}",
            f"$s.WorkingDirectory = {ps_quote(workdir)}",
            "$s.Save()",
        ]
    return "\n".join(lines) + "\n"


def powershell_args(script):
    """argv for a hidden PowerShell run; -EncodedCommand avoids every quoting and encoding problem."""
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc]


def delayed_delete_command(install_dir):
    """cmd.exe command line (one string) that deletes install_dir after this process has exited.

    Waits 2 s, then retries rmdir every 2 s (up to 30 times) because the running interpreter keeps files locked.
    """
    d = f'"{install_dir}"'
    inner = (
        "ping -n 3 127.0.0.1 >nul & "
        f"for /l %i in (1,1,30) do @if exist {d} (rmdir /s /q {d} 2>nul & ping -n 3 127.0.0.1 >nul)"
    )
    return f'cmd.exe /d /s /c "{inner}"'


def shortcut_items(install_dir, start_menu, desktop):
    pythonw = os.path.join(install_dir, "python", "pythonw.exe")
    app_dir = os.path.join(install_dir, "app")
    main_args = f'"{os.path.join(app_dir, "pokervoice_app.pyw")}"'
    uninstall_args = f'"{os.path.join(install_dir, "setup_app.py")}" --uninstall'
    return [
        (os.path.join(start_menu, f"{APP_NAME}.lnk"), pythonw, main_args, app_dir),
        (os.path.join(desktop, f"{APP_NAME}.lnk"), pythonw, main_args, app_dir),
        (os.path.join(start_menu, f"{APP_NAME} 제거.lnk"), pythonw, uninstall_args, install_dir),
    ]


def final_message(mode, ok, results):
    """Korean summary lines for the end of a run."""
    if mode == "uninstall":
        if not ok:
            return ["제거 중 문제가 생겼습니다.", _first_failure(results)]
        return ["제거했습니다.", MSG_KEPT]
    if not ok:
        return ["설치하지 못했습니다.", _first_failure(results), "자세한 내용: %APPDATA%\\PokerVoice\\setup.log"]
    lines = ["설치가 끝났습니다."]
    for sid in ("shortcuts", "vbcable", "launch"):
        status, msg = results.get(sid, ("", ""))
        if status in ("warning", "reboot", "manual") and msg:
            lines.append(msg)
    lines.append(MSG_DISCORD)
    lines.append(MSG_DEFAULT_DEVICE)
    return lines


def _first_failure(results):
    for status, msg in results.values():
        if status == "failed":
            return msg
    return ""


def same_path(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


# --------------------------------------------------------------------------- side effects


class Env:
    """Every side effect of the installer. Tests subclass this."""

    def local_appdata(self):
        return os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")

    def appdata(self):
        return os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")

    def install_dir(self):
        return os.path.join(self.local_appdata(), *INSTALL_SUBDIR.split("\\"))

    def _shell_folder(self, csidl, fallback):
        if os.name == "nt":
            try:
                import ctypes

                buf = ctypes.create_unicode_buffer(260)
                if ctypes.windll.shell32.SHGetFolderPathW(0, csidl, 0, 0, buf) == 0 and buf.value:
                    return buf.value
            except Exception:
                pass
        return fallback

    def desktop_dir(self):
        return self._shell_folder(0x10, os.path.join(os.path.expanduser("~"), "Desktop"))  # CSIDL_DESKTOPDIRECTORY

    def start_menu_dir(self):
        fallback = os.path.join(self.appdata(), "Microsoft", "Windows", "Start Menu", "Programs")
        return self._shell_folder(0x02, fallback)  # CSIDL_PROGRAMS (per user)

    def sleep(self, seconds):
        import time

        time.sleep(seconds)

    def rename(self, src, dst):
        os.rename(src, dst)

    def run_hidden(self, args):
        """Run a command without a console window. Returns (returncode, stdout text); (-1, message) when it cannot start."""
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            p = subprocess.run(args, capture_output=True, creationflags=flags, timeout=120)
        except Exception as e:
            return -1, str(e)
        return p.returncode, p.stdout.decode("utf-8", "replace")

    def run_detached(self, cmdline):
        """Start a command line (string) fully detached and hidden; does not wait."""
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(cmdline, creationflags=flags, close_fds=True, cwd=tempfile.gettempdir(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def run_elevated_and_wait(self, exe, params):
        """ShellExecuteEx with verb runas; wait for exit. Returns the exit code, ELEVATION_DECLINED or ELEVATION_FAILED."""
        if os.name != "nt":
            return ELEVATION_FAILED
        import ctypes
        from ctypes import wintypes

        class SHELLEXECUTEINFOW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
            ]

        SEE_MASK_NOCLOSEPROCESS = 0x00000040
        ERROR_CANCELLED = 1223
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
        shell32.ShellExecuteExW.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        info = SHELLEXECUTEINFOW()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = SEE_MASK_NOCLOSEPROCESS
        info.lpVerb = "runas"
        info.lpFile = exe
        info.lpParameters = params
        info.lpDirectory = os.path.dirname(exe)
        info.nShow = 0  # SW_HIDE
        if not shell32.ShellExecuteExW(ctypes.byref(info)):
            return ELEVATION_DECLINED if ctypes.get_last_error() == ERROR_CANCELLED else ELEVATION_FAILED
        if not info.hProcess:
            return ELEVATION_FAILED
        try:
            kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
            code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code)):
                return ELEVATION_FAILED
            return int(code.value)
        finally:
            kernel32.CloseHandle(info.hProcess)

    def download(self, url, dest):
        req = urllib.request.Request(url, headers={"User-Agent": "PokerVoice-Setup"})
        with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)

    def cable_present(self):
        """True when an audio device named '*CABLE Input*' exists. PortAudio is re-initialized to see new devices."""
        try:
            import sounddevice as sd

            try:
                sd._terminate()
                sd._initialize()
            except Exception:
                pass
            return any("CABLE Input" in d["name"] for d in sd.query_devices())
        except Exception:
            return False

    def app_running(self):
        """True when the app's single-instance port is taken."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", APP_PORT))
            return False
        except OSError:
            return True
        finally:
            s.close()

    def request_app_quit(self):
        try:
            with socket.create_connection(("127.0.0.1", APP_PORT), timeout=1.0) as c:
                c.sendall(b"quit\n")
            return True
        except OSError:
            return False

    def launch_app(self, install_dir):
        app_dir = os.path.join(install_dir, "app")
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([os.path.join(install_dir, "python", "pythonw.exe"), os.path.join(app_dir, "pokervoice_app.pyw")],
                         cwd=app_dir, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def open_url(self, url):
        import webbrowser

        webbrowser.open(url)

    def set_autostart(self, install_dir, enabled):
        """HKCU Run entry (same key/value as app/autostart.py). No-op off Windows."""
        if os.name != "nt":
            return False
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                cmd = (f'"{os.path.join(install_dir, "python", "pythonw.exe")}" '
                       f'"{os.path.join(install_dir, "app", "pokervoice_app.pyw")}" --minimized')
                winreg.SetValueEx(key, AUTOSTART_VALUE, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_VALUE)
                except FileNotFoundError:
                    pass
        return bool(enabled)


# --------------------------------------------------------------------------- log


def log_path(env):
    return os.path.join(env.appdata(), "PokerVoice", "setup.log")


def make_log(env):
    """Return a function appending one timestamped line (or a traceback block) to setup.log. Never raises."""
    lock = threading.Lock()

    def log(text):
        try:
            path = log_path(env)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            stamp = datetime.datetime.now().isoformat(timespec="seconds")
            with lock, open(path, "a", encoding="utf-8") as f:
                f.write(f"{stamp} {text}\n")
        except Exception:
            pass

    return log


# --------------------------------------------------------------------------- install steps


def _wait_until_stopped(env):
    for _ in range(STOP_WAIT_POLLS):
        if not env.app_running():
            return True
        env.sleep(POLL_INTERVAL)
    return not env.app_running()


def step_stop_running(env, ctx):
    was_running = env.app_running()
    env.request_app_quit()
    if _wait_until_stopped(env):
        return "ok", "실행 중이던 PokerVoice를 종료했습니다." if was_running else "실행 중인 앱이 없습니다."
    return "warning", "실행 중인 앱이 아직 종료되지 않았습니다."


def _rmtree_strict(path):
    if os.path.lexists(path):
        shutil.rmtree(path)


def step_copy_files(env, ctx):
    source, dest = ctx["source_dir"], ctx["install_dir"]
    if os.path.isdir(dest) and same_path(source, dest):
        return "skipped", "이미 설치 위치에서 실행 중입니다."
    staging, old = dest + ".new", dest + ".old"
    try:
        _rmtree_strict(staging)
        _rmtree_strict(old)
    except OSError as e:
        return "failed", f"이전 설치 임시 폴더를 지우지 못했습니다. {MSG_IN_USE} ({e})"
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        os.makedirs(staging)
        for name in ("python", "app"):
            shutil.copytree(os.path.join(source, name), os.path.join(staging, name))
        shutil.copy2(os.path.join(source, "setup_app.py"), os.path.join(staging, "setup_app.py"))
    except OSError as e:
        shutil.rmtree(staging, ignore_errors=True)
        return "failed", f"파일을 복사하지 못했습니다: {e}"
    if os.path.lexists(dest):
        try:
            env.rename(dest, old)
        except OSError:
            shutil.rmtree(staging, ignore_errors=True)
            return "failed", MSG_IN_USE
    try:
        env.rename(staging, dest)
    except OSError as e:
        if os.path.lexists(old) and not os.path.lexists(dest):
            try:
                env.rename(old, dest)  # put the previous install back
            except OSError:
                pass
        shutil.rmtree(staging, ignore_errors=True)
        return "failed", f"새 파일을 설치 위치로 옮기지 못했습니다: {e}"
    shutil.rmtree(old, ignore_errors=True)
    return "ok", "파일을 복사했습니다."


def step_shortcuts(env, ctx):
    try:
        start_menu, desktop = env.start_menu_dir(), env.desktop_dir()
        for d in (start_menu, desktop):
            os.makedirs(d, exist_ok=True)
        items = shortcut_items(ctx["install_dir"], start_menu, desktop)
        rc, out = env.run_hidden(powershell_args(shortcut_script(items)))
    except Exception as e:
        return "warning", f"바로가기를 만들지 못했습니다: {e}"
    missing = [lnk for lnk, *_rest in items if not os.path.exists(lnk)]
    if rc != 0 or missing:
        ctx["log"](f"shortcut powershell rc={rc} out={out!r} missing={missing}")
        return "warning", "바로가기를 만들지 못했습니다. 설치 폴더의 app\\pokervoice_app.pyw로 직접 실행할 수 있습니다."
    return "ok", "바로가기를 만들었습니다."


def _find_file(root, name):
    for folder, _dirs, files in os.walk(root):
        for f in files:
            if f.lower() == name.lower():
                return os.path.join(folder, f)
    return None


def _manual(env, reason):
    env.open_url(VBCABLE_PAGE)
    return "manual", (f"{reason} 열린 페이지(vb-audio.com/Cable)에서 VB-Cable을 내려받아 설치한 뒤 "
                      "PokerVoice를 실행하세요.")


def step_vbcable(env, ctx):
    if env.cable_present():
        ctx["cable_ready"] = True
        return "skipped", "VB-Cable이 이미 설치되어 있습니다."
    tmp = tempfile.mkdtemp(prefix="pokervoice-vbcable-")
    try:
        zip_path = os.path.join(tmp, "vbcable.zip")
        downloaded = False
        for url in VBCABLE_URLS:
            try:
                env.download(url, zip_path)
                downloaded = True
                break
            except Exception as e:
                ctx["log"](f"download failed {url}: {e}")
        if not downloaded:
            return _manual(env, "VB-Cable을 내려받지 못했습니다.")
        try:
            extract_dir = os.path.join(tmp, "x")
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(extract_dir)
        except (zipfile.BadZipFile, OSError) as e:
            ctx["log"](f"extract failed: {e}")
            return _manual(env, "내려받은 VB-Cable 파일을 열지 못했습니다.")
        exe = _find_file(extract_dir, VBCABLE_SETUP_EXE)
        if exe is None:
            return _manual(env, "내려받은 파일에서 설치 프로그램을 찾지 못했습니다.")
        rc = env.run_elevated_and_wait(exe, VBCABLE_ARGS)
        ctx["log"](f"vbcable setup rc={rc}")
        if rc == ELEVATION_DECLINED:
            return _manual(env, "관리자 권한 요청이 거절되어 VB-Cable을 설치하지 못했습니다.")
        if rc == ELEVATION_FAILED:
            return _manual(env, "VB-Cable 설치 프로그램을 시작하지 못했습니다.")
        for _ in range(CABLE_WAIT_POLLS):
            if env.cable_present():
                ctx["cable_ready"] = True
                return "ok", "VB-Cable을 설치했습니다."
            env.sleep(POLL_INTERVAL)
        if env.cable_present():
            ctx["cable_ready"] = True
            return "ok", "VB-Cable을 설치했습니다."
        suffix = f" (설치 프로그램 종료 코드 {rc})" if rc != 0 else ""
        return "reboot", "재부팅 후 PokerVoice를 실행하세요" + suffix
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def step_launch(env, ctx):
    if not ctx.get("cable_ready"):
        return "skipped", "VB-Cable을 사용할 수 있게 되면 시작 메뉴에서 PokerVoice를 실행하세요."
    env.launch_app(ctx["install_dir"])
    return "ok", "PokerVoice를 실행했습니다."


INSTALL_FUNCS = {
    "stop_running": step_stop_running,
    "copy_files": step_copy_files,
    "shortcuts": step_shortcuts,
    "vbcable": step_vbcable,
    "launch": step_launch,
}


def _run_steps(steps, funcs, ctx, report):
    """Run steps in order; stop after the first 'failed'. Returns (ok, {step_id: (status, message)})."""
    results = {}
    for sid, _label in steps:
        report(sid, "running", "")
        try:
            status, msg = funcs[sid](ctx["env"], ctx)
        except Exception as e:
            ctx["log"](f"step {sid} raised:\n{traceback.format_exc()}")
            status, msg = "failed", f"예상치 못한 오류: {e}"
        results[sid] = (status, msg)
        report(sid, status, msg)
        if status == "failed":
            break
    return not any(s == "failed" for s, _ in results.values()), results


def _logged_report(report, log):
    def inner(sid, status, msg):
        if status != "running":
            log(f"step {sid}: {status} {msg}")
        if report is not None:
            report(sid, status, msg)

    return inner


def install(env, source_dir, report=None, log=None):
    """Run the install steps. Returns (ok, results)."""
    log = log or make_log(env)
    ctx = {"env": env, "source_dir": source_dir, "install_dir": env.install_dir(), "log": log}
    return _run_steps(INSTALL_STEPS, INSTALL_FUNCS, ctx, _logged_report(report, log))


# --------------------------------------------------------------------------- uninstall


def un_stop_running(env, ctx):
    return step_stop_running(env, ctx)


def un_autostart(env, ctx):
    env.set_autostart(ctx["install_dir"], False)
    return "ok", "자동 시작을 해제했습니다."


def un_shortcuts(env, ctx):
    removed = 0
    for lnk, *_rest in shortcut_items(ctx["install_dir"], env.start_menu_dir(), env.desktop_dir()):
        try:
            os.remove(lnk)
            removed += 1
        except FileNotFoundError:
            pass
        except OSError as e:
            ctx["log"](f"cannot delete {lnk}: {e}")
    return "ok", f"바로가기 {removed}개를 삭제했습니다."


def un_files(env, ctx):
    env.run_detached(delayed_delete_command(ctx["install_dir"]))
    return "ok", "이 창을 닫으면 설치 폴더가 곧 삭제됩니다."


UNINSTALL_FUNCS = {
    "stop_running": un_stop_running,
    "autostart": un_autostart,
    "shortcuts": un_shortcuts,
    "files": un_files,
}


def uninstall(env, report=None, log=None):
    """Remove shortcuts, autostart and the install dir. VB-Cable and %APPDATA%\\PokerVoice stay. Returns (ok, results)."""
    log = log or make_log(env)
    ctx = {"env": env, "install_dir": env.install_dir(), "log": log}
    return _run_steps(UNINSTALL_STEPS, UNINSTALL_FUNCS, ctx, _logged_report(report, log))


# --------------------------------------------------------------------------- UI


def run_ui(env, mode="install", source_dir=None, auto_close_ms=None, log=None):
    """Progress window. Blocks until closed. Returns {'states', 'messages', 'errors', 'final', 'ok'}.

    The worker thread only puts events on a queue; every Tk call happens in root.after callbacks.
    auto_close_ms closes the window that long after the run ends (tests).
    """
    import tkinter as tk
    from tkinter import ttk

    log = log or make_log(env)
    steps = UNINSTALL_STEPS if mode == "uninstall" else INSTALL_STEPS
    out = {"states": {sid: "pending" for sid, _ in steps}, "messages": {}, "errors": [], "final": "", "ok": False}

    root = tk.Tk()

    def on_cb_error(exc, val, tb):
        out["errors"].append("".join(traceback.format_exception(exc, val, tb)))
        log("tk callback error:\n" + out["errors"][-1])

    root.report_callback_exception = on_cb_error
    root.title("PokerVoice 제거" if mode == "uninstall" else "PokerVoice 설치")
    root.geometry("420x300")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    state_labels = {}
    for i, (sid, label) in enumerate(steps):
        ttk.Label(frame, text=label).grid(row=i, column=0, sticky="w", pady=1)
        lab = ttk.Label(frame, text=STATE_TEXT["pending"], width=10, anchor="e")
        lab.grid(row=i, column=1, sticky="e", pady=1)
        state_labels[sid] = lab
    frame.columnconfigure(0, weight=1)
    bar = ttk.Progressbar(frame, maximum=len(steps), mode="determinate")
    bar.grid(row=len(steps), column=0, columnspan=2, sticky="ew", pady=(10, 6))
    msg_var = tk.StringVar(value="")
    ttk.Label(frame, textvariable=msg_var, wraplength=390, justify="left").grid(
        row=len(steps) + 1, column=0, columnspan=2, sticky="nw")
    close_btn = ttk.Button(frame, text="닫기", command=root.destroy, state="disabled")
    close_btn.grid(row=len(steps) + 2, column=1, sticky="se", pady=(8, 0))
    frame.rowconfigure(len(steps) + 1, weight=1)
    root.protocol("WM_DELETE_WINDOW", lambda: None if close_btn["state"] == "disabled" else root.destroy())

    events = queue.Queue()

    def report(sid, status, msg):
        events.put(("step", sid, status, msg))

    def worker():
        try:
            if mode == "uninstall":
                ok, results = uninstall(env, report, log)
            else:
                ok, results = install(env, source_dir, report, log)
            events.put(("done", ok, results))
        except Exception as e:
            log("worker raised:\n" + traceback.format_exc())
            events.put(("done", False, {"worker": ("failed", f"예상치 못한 오류: {e}")}))

    def pump():
        try:
            while True:
                ev = events.get_nowait()
                if ev[0] == "step":
                    _k, sid, status, msg = ev
                    out["states"][sid] = status
                    out["messages"][sid] = msg
                    state_labels[sid].configure(text=STATE_TEXT.get(status, status))
                    done_count = sum(1 for s in out["states"].values() if s not in ("pending", "running"))
                    bar["value"] = done_count
                    if msg:
                        msg_var.set(msg)
                else:
                    _k, ok, results = ev
                    out["ok"] = ok
                    out["final"] = "\n".join(final_message(mode, ok, results))
                    msg_var.set(out["final"])
                    close_btn.configure(state="normal")
                    if auto_close_ms is not None:
                        root.after(auto_close_ms, root.destroy)
                    return
        except queue.Empty:
            pass
        root.after(50, pump)

    threading.Thread(target=worker, name="setup-worker", daemon=True).start()
    root.after(50, pump)
    root.mainloop()
    return out


# --------------------------------------------------------------------------- entry


def main(argv=None, env=None, source_dir=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    env = env or Env()
    source_dir = source_dir or os.path.dirname(os.path.abspath(__file__))
    mode = "uninstall" if "--uninstall" in argv else "install"
    silent = "--silent" in argv
    log = make_log(env)

    def hook(exc_type, exc, tb):
        log("uncaught exception:\n" + "".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)
    log(f"start mode={mode} silent={silent} source={source_dir}")
    try:
        if silent:
            if mode == "uninstall":
                ok, _ = uninstall(env, None, log)
            else:
                ok, _ = install(env, source_dir, None, log)
            return 0 if ok else 1
        result = run_ui(env, mode, source_dir, log=log)
        return 0 if result["ok"] else 1
    except Exception as e:
        hook(type(e), e, e.__traceback__)
        try:
            from tkinter import messagebox

            messagebox.showerror("PokerVoice", f"오류가 발생했습니다.\n{e}\n\n자세한 내용: {log_path(env)}")
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
