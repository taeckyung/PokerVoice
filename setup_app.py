"""PokerVoice all-in-one installer logic.

Runs from the self-extracted temp folder (python\\pythonw.exe setup_app.py) and installs the tree next to it into
%LOCALAPPDATA%\\Programs\\PokerVoice. Every side effect lives in `Env`, so tests run on Linux with a fake Env.
Only stdlib modules are imported at module level; `sounddevice` is imported lazily inside Env.cable_present.
"""
import base64
import datetime
import json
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
    ("stop_running", "step.stop_running"),
    ("copy_files", "step.copy_files"),
    ("shortcuts", "step.shortcuts"),
    ("vbcable", "step.vbcable"),
    ("launch", "step.launch"),
]
UNINSTALL_STEPS = [
    ("stop_running", "step.stop_running"),
    ("autostart", "step.autostart"),
    ("shortcuts", "step.un_shortcuts"),
    ("files", "step.files"),
]
STATE_KEYS = {
    "pending": "state.pending",
    "running": "state.running",
    "ok": "state.ok",
    "skipped": "state.skipped",
    "warning": "state.check",
    "reboot": "state.check",
    "manual": "state.check",
    "failed": "state.failed",
}

UNINSTALL_LNK = f"Uninstall {APP_NAME}.lnk"  # same name in every language
LEGACY_UNINSTALL_LNK = "PokerVoice 제거.lnk"  # created by earlier versions; removed on install and uninstall

# --------------------------------------------------------------------------- texts (this file must not import from app/)

LANGUAGES = ("en", "ko", "zh", "ja")
DEFAULT_LANGUAGE = "en"
LANGID_PRIMARY = {0x12: "ko", 0x04: "zh", 0x11: "ja"}  # primary language ids; everything else is English

TEXTS = {
    "en": {
        "step.stop_running": "Close the running app",
        "step.copy_files": "Copy files",
        "step.shortcuts": "Create shortcuts",
        "step.vbcable": "Virtual audio cable (VB-Cable)",
        "step.launch": "Start PokerVoice",
        "step.autostart": "Remove startup entry",
        "step.un_shortcuts": "Delete shortcuts",
        "step.files": "Delete install folder",
        "state.pending": "Waiting",
        "state.running": "In progress",
        "state.ok": "Done",
        "state.skipped": "Skipped",
        "state.check": "Check",
        "state.failed": "Failed",
        "ui.close": "Close",
        "title.install": "PokerVoice Setup",
        "title.uninstall": "PokerVoice Uninstall",
        "msg.in_use": "Close the running PokerVoice and run this again.",
        "msg.discord": "In Discord voice settings, set the input device to CABLE Output.",
        "msg.default_device": "The driver install may have changed the Windows default sound device to CABLE. Check your sound settings.",
        "msg.kept": "VB-Cable and your settings (%APPDATA%\\PokerVoice) were left in place.",
        "error.unexpected": "Unexpected error: {e}",
        "error.fatal": "An error occurred.\n{e}\n\nDetails: {log}",
        "stop.was_running": "Closed the running PokerVoice.",
        "stop.none": "No app was running.",
        "stop.still": "The running app has not closed yet.",
        "copy.same": "Already running from the install location.",
        "copy.tmp_fail": "Could not remove the leftover temporary folder of a previous install. {in_use} ({e})",
        "copy.fail": "Could not copy the files: {e}",
        "copy.move_fail": "Could not move the new files into place: {e}",
        "copy.ok": "Files copied.",
        "lnk.fail_exc": "Could not create the shortcuts: {e}",
        "lnk.fail": "Could not create the shortcuts. You can start the app from app\\pokervoice_app.pyw in the install folder.",
        "lnk.ok": "Shortcuts created.",
        "manual.tail": "Download and install VB-Cable from the page that just opened (vb-audio.com/Cable), then start PokerVoice.",
        "cable.download_fail": "Could not download VB-Cable.",
        "cable.zip_fail": "Could not open the downloaded VB-Cable file.",
        "cable.no_exe": "The installer was not found in the downloaded file.",
        "cable.declined": "The administrator prompt was declined, so VB-Cable was not installed.",
        "cable.start_fail": "Could not start the VB-Cable installer.",
        "cable.already": "VB-Cable is already installed.",
        "cable.installed": "VB-Cable installed.",
        "cable.reboot": "Restart Windows, then start PokerVoice",
        "cable.reboot_code": " (installer exit code {rc})",
        "launch.skipped": "Start PokerVoice from the Start menu once VB-Cable is available.",
        "launch.ok": "PokerVoice started.",
        "un.autostart": "Startup entry removed.",
        "un.lnk": "Deleted {n} shortcut(s).",
        "un.files": "The install folder will be deleted shortly after you close this window.",
        "final.uninstall_problem": "Something went wrong while uninstalling.",
        "final.uninstalled": "Uninstalled.",
        "final.install_fail": "Setup could not finish.",
        "final.log": "Details: %APPDATA%\\PokerVoice\\setup.log",
        "final.installed": "Setup is complete.",
    },
    "ko": {
        "step.stop_running": "실행 중인 앱 종료",
        "step.copy_files": "파일 복사",
        "step.shortcuts": "바로가기 만들기",
        "step.vbcable": "가상 오디오 케이블(VB-Cable)",
        "step.launch": "PokerVoice 실행",
        "step.autostart": "자동 시작 해제",
        "step.un_shortcuts": "바로가기 삭제",
        "step.files": "설치 폴더 삭제",
        "state.pending": "대기",
        "state.running": "진행 중",
        "state.ok": "완료",
        "state.skipped": "건너뜀",
        "state.check": "확인 필요",
        "state.failed": "실패",
        "ui.close": "닫기",
        "title.install": "PokerVoice 설치",
        "title.uninstall": "PokerVoice 제거",
        "msg.in_use": "실행 중인 PokerVoice를 종료한 뒤 다시 실행하세요",
        "msg.discord": "Discord 음성 설정에서 입력 장치를 CABLE Output으로 바꾸세요.",
        "msg.default_device": "드라이버를 설치하면 Windows 기본 소리 장치가 CABLE로 바뀌었을 수 있습니다. 소리 설정에서 확인하세요.",
        "msg.kept": "VB-Cable과 사용자 설정(%APPDATA%\\PokerVoice)은 그대로 남겨 두었습니다.",
        "error.unexpected": "예상치 못한 오류: {e}",
        "error.fatal": "오류가 발생했습니다.\n{e}\n\n자세한 내용: {log}",
        "stop.was_running": "실행 중이던 PokerVoice를 종료했습니다.",
        "stop.none": "실행 중인 앱이 없습니다.",
        "stop.still": "실행 중인 앱이 아직 종료되지 않았습니다.",
        "copy.same": "이미 설치 위치에서 실행 중입니다.",
        "copy.tmp_fail": "이전 설치 임시 폴더를 지우지 못했습니다. {in_use} ({e})",
        "copy.fail": "파일을 복사하지 못했습니다: {e}",
        "copy.move_fail": "새 파일을 설치 위치로 옮기지 못했습니다: {e}",
        "copy.ok": "파일을 복사했습니다.",
        "lnk.fail_exc": "바로가기를 만들지 못했습니다: {e}",
        "lnk.fail": "바로가기를 만들지 못했습니다. 설치 폴더의 app\\pokervoice_app.pyw로 직접 실행할 수 있습니다.",
        "lnk.ok": "바로가기를 만들었습니다.",
        "manual.tail": "열린 페이지(vb-audio.com/Cable)에서 VB-Cable을 내려받아 설치한 뒤 PokerVoice를 실행하세요.",
        "cable.download_fail": "VB-Cable을 내려받지 못했습니다.",
        "cable.zip_fail": "내려받은 VB-Cable 파일을 열지 못했습니다.",
        "cable.no_exe": "내려받은 파일에서 설치 프로그램을 찾지 못했습니다.",
        "cable.declined": "관리자 권한 요청이 거절되어 VB-Cable을 설치하지 못했습니다.",
        "cable.start_fail": "VB-Cable 설치 프로그램을 시작하지 못했습니다.",
        "cable.already": "VB-Cable이 이미 설치되어 있습니다.",
        "cable.installed": "VB-Cable을 설치했습니다.",
        "cable.reboot": "재부팅 후 PokerVoice를 실행하세요",
        "cable.reboot_code": " (설치 프로그램 종료 코드 {rc})",
        "launch.skipped": "VB-Cable을 사용할 수 있게 되면 시작 메뉴에서 PokerVoice를 실행하세요.",
        "launch.ok": "PokerVoice를 실행했습니다.",
        "un.autostart": "자동 시작을 해제했습니다.",
        "un.lnk": "바로가기 {n}개를 삭제했습니다.",
        "un.files": "이 창을 닫으면 설치 폴더가 곧 삭제됩니다.",
        "final.uninstall_problem": "제거 중 문제가 생겼습니다.",
        "final.uninstalled": "제거했습니다.",
        "final.install_fail": "설치하지 못했습니다.",
        "final.log": "자세한 내용: %APPDATA%\\PokerVoice\\setup.log",
        "final.installed": "설치가 끝났습니다.",
    },
    "zh": {
        "step.stop_running": "关闭正在运行的应用",
        "step.copy_files": "复制文件",
        "step.shortcuts": "创建快捷方式",
        "step.vbcable": "虚拟声卡（VB-Cable）",
        "step.launch": "启动 PokerVoice",
        "step.autostart": "取消开机启动",
        "step.un_shortcuts": "删除快捷方式",
        "step.files": "删除安装文件夹",
        "state.pending": "等待",
        "state.running": "进行中",
        "state.ok": "完成",
        "state.skipped": "已跳过",
        "state.check": "需确认",
        "state.failed": "失败",
        "ui.close": "关闭",
        "title.install": "PokerVoice 安装",
        "title.uninstall": "PokerVoice 卸载",
        "msg.in_use": "请先关闭正在运行的 PokerVoice，然后重新运行。",
        "msg.discord": "请在 Discord 语音设置中把输入设备改为 CABLE Output。",
        "msg.default_device": "安装驱动后，Windows 的默认声音设备可能已变为 CABLE。请在声音设置中确认。",
        "msg.kept": "VB-Cable 和用户设置（%APPDATA%\\PokerVoice）已保留。",
        "error.unexpected": "发生意外错误：{e}",
        "error.fatal": "发生错误。\n{e}\n\n详情：{log}",
        "stop.was_running": "已关闭正在运行的 PokerVoice。",
        "stop.none": "没有正在运行的应用。",
        "stop.still": "正在运行的应用尚未关闭。",
        "copy.same": "已在安装位置运行。",
        "copy.tmp_fail": "无法删除上次安装留下的临时文件夹。{in_use}（{e}）",
        "copy.fail": "无法复制文件：{e}",
        "copy.move_fail": "无法把新文件移动到安装位置：{e}",
        "copy.ok": "文件已复制。",
        "lnk.fail_exc": "无法创建快捷方式：{e}",
        "lnk.fail": "无法创建快捷方式。可以直接运行安装文件夹中的 app\\pokervoice_app.pyw。",
        "lnk.ok": "快捷方式已创建。",
        "manual.tail": "请在已打开的页面（vb-audio.com/Cable）下载并安装 VB-Cable，然后启动 PokerVoice。",
        "cable.download_fail": "无法下载 VB-Cable。",
        "cable.zip_fail": "无法打开下载的 VB-Cable 文件。",
        "cable.no_exe": "在下载的文件中找不到安装程序。",
        "cable.declined": "管理员权限请求被拒绝，VB-Cable 未能安装。",
        "cable.start_fail": "无法启动 VB-Cable 安装程序。",
        "cable.already": "VB-Cable 已安装。",
        "cable.installed": "VB-Cable 已安装。",
        "cable.reboot": "请重启电脑后再启动 PokerVoice",
        "cable.reboot_code": "（安装程序退出代码 {rc}）",
        "launch.skipped": "VB-Cable 可用后，请从开始菜单启动 PokerVoice。",
        "launch.ok": "PokerVoice 已启动。",
        "un.autostart": "已取消开机启动。",
        "un.lnk": "已删除 {n} 个快捷方式。",
        "un.files": "关闭此窗口后，安装文件夹将很快被删除。",
        "final.uninstall_problem": "卸载时出现问题。",
        "final.uninstalled": "已卸载。",
        "final.install_fail": "安装未能完成。",
        "final.log": "详情：%APPDATA%\\PokerVoice\\setup.log",
        "final.installed": "安装完成。",
    },
    "ja": {
        "step.stop_running": "実行中のアプリを終了",
        "step.copy_files": "ファイルのコピー",
        "step.shortcuts": "ショートカットの作成",
        "step.vbcable": "仮想オーディオケーブル（VB-Cable）",
        "step.launch": "PokerVoice を起動",
        "step.autostart": "自動起動の解除",
        "step.un_shortcuts": "ショートカットの削除",
        "step.files": "インストールフォルダーの削除",
        "state.pending": "待機",
        "state.running": "処理中",
        "state.ok": "完了",
        "state.skipped": "スキップ",
        "state.check": "要確認",
        "state.failed": "失敗",
        "ui.close": "閉じる",
        "title.install": "PokerVoice セットアップ",
        "title.uninstall": "PokerVoice アンインストール",
        "msg.in_use": "実行中の PokerVoice を終了してから、もう一度実行してください。",
        "msg.discord": "Discord の音声設定で、入力デバイスを CABLE Output に変更してください。",
        "msg.default_device": "ドライバーのインストールにより、Windows の既定のサウンドデバイスが CABLE に変わった可能性があります。サウンド設定を確認してください。",
        "msg.kept": "VB-Cable とユーザー設定（%APPDATA%\\PokerVoice）はそのまま残しました。",
        "error.unexpected": "予期しないエラー: {e}",
        "error.fatal": "エラーが発生しました。\n{e}\n\n詳細: {log}",
        "stop.was_running": "実行中の PokerVoice を終了しました。",
        "stop.none": "実行中のアプリはありません。",
        "stop.still": "実行中のアプリがまだ終了していません。",
        "copy.same": "すでにインストール先から実行されています。",
        "copy.tmp_fail": "以前のインストールの一時フォルダーを削除できませんでした。{in_use}（{e}）",
        "copy.fail": "ファイルをコピーできませんでした: {e}",
        "copy.move_fail": "新しいファイルをインストール先へ移動できませんでした: {e}",
        "copy.ok": "ファイルをコピーしました。",
        "lnk.fail_exc": "ショートカットを作成できませんでした: {e}",
        "lnk.fail": "ショートカットを作成できませんでした。インストールフォルダーの app\\pokervoice_app.pyw から直接起動できます。",
        "lnk.ok": "ショートカットを作成しました。",
        "manual.tail": "開いたページ（vb-audio.com/Cable）から VB-Cable をダウンロードしてインストールし、PokerVoice を起動してください。",
        "cable.download_fail": "VB-Cable をダウンロードできませんでした。",
        "cable.zip_fail": "ダウンロードした VB-Cable のファイルを開けませんでした。",
        "cable.no_exe": "ダウンロードしたファイルにインストーラーが見つかりませんでした。",
        "cable.declined": "管理者権限の要求が拒否されたため、VB-Cable をインストールできませんでした。",
        "cable.start_fail": "VB-Cable のインストーラーを起動できませんでした。",
        "cable.already": "VB-Cable はすでにインストールされています。",
        "cable.installed": "VB-Cable をインストールしました。",
        "cable.reboot": "再起動してから PokerVoice を起動してください",
        "cable.reboot_code": "（インストーラーの終了コード {rc}）",
        "launch.skipped": "VB-Cable が使えるようになったら、スタートメニューから PokerVoice を起動してください。",
        "launch.ok": "PokerVoice を起動しました。",
        "un.autostart": "自動起動を解除しました。",
        "un.lnk": "ショートカットを {n} 個削除しました。",
        "un.files": "このウィンドウを閉じると、まもなくインストールフォルダーが削除されます。",
        "final.uninstall_problem": "アンインストール中に問題が発生しました。",
        "final.uninstalled": "アンインストールしました。",
        "final.install_fail": "インストールを完了できませんでした。",
        "final.log": "詳細: %APPDATA%\\PokerVoice\\setup.log",
        "final.installed": "インストールが完了しました。",
    },
}


def t(lang, key, **fmt):
    """Installer text in `lang` (English when the key or language is missing, then the key itself)."""
    text = TEXTS.get(lang, {}).get(key)
    if text is None:
        text = TEXTS[DEFAULT_LANGUAGE].get(key, key)
    return text.format(**fmt) if fmt else text


def language_from_langid(langid):
    """Language code for a Windows UI language id (0x0412 -> 'ko'); primary language id in the low 10 bits."""
    return LANGID_PRIMARY.get(int(langid) & 0x3FF, DEFAULT_LANGUAGE)


class Msg(str):
    """A localized message that also remembers its English text, which is what setup.log records."""

    english = ""


def _tx(ctx, key, **fmt):
    en_fmt = {k: (v.english if isinstance(v, Msg) else v) for k, v in fmt.items()}
    m = Msg(t(ctx.get("lang", DEFAULT_LANGUAGE), key, **fmt))
    m.english = t(DEFAULT_LANGUAGE, key, **en_fmt)
    return m


def _cat(first, second, sep=""):
    """Concatenate two Msg values; English text is joined with a plain space unless `sep` is empty."""
    m = Msg(str(first) + sep + str(second))
    m.english = first.english + (" " if sep else "") + second.english
    return m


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
        (os.path.join(start_menu, UNINSTALL_LNK), pythonw, uninstall_args, install_dir),
    ]


def final_message(mode, ok, results, lang=DEFAULT_LANGUAGE):
    """Summary lines for the end of a run, in `lang`."""
    if mode == "uninstall":
        if not ok:
            return [t(lang, "final.uninstall_problem"), _first_failure(results)]
        return [t(lang, "final.uninstalled"), t(lang, "msg.kept")]
    if not ok:
        return [t(lang, "final.install_fail"), _first_failure(results), t(lang, "final.log")]
    lines = [t(lang, "final.installed")]
    for sid in ("shortcuts", "vbcable", "launch"):
        status, msg = results.get(sid, ("", ""))
        if status in ("warning", "reboot", "manual") and msg:
            lines.append(msg)
    lines.append(t(lang, "msg.discord"))
    lines.append(t(lang, "msg.default_device"))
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

    def ui_language(self):
        """Installer language from the Windows UI language; English elsewhere or when it cannot be read."""
        if os.name == "nt":
            try:
                import ctypes

                return language_from_langid(ctypes.windll.kernel32.GetUserDefaultUILanguage())
            except Exception:
                pass
        return DEFAULT_LANGUAGE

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
        return "ok", _tx(ctx, "stop.was_running" if was_running else "stop.none")
    return "warning", _tx(ctx, "stop.still")


def _rmtree_strict(path):
    if os.path.lexists(path):
        shutil.rmtree(path)


def _seed_config(env, ctx):
    """A fresh install stores the installer language in the app config; an existing config file is never touched."""
    path = os.path.join(env.appdata(), "PokerVoice", "config.json")
    if os.path.exists(path):
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"language": ctx.get("lang", DEFAULT_LANGUAGE)}, f)
    except OSError as e:
        ctx["log"](f"could not write initial config: {e}")


def step_copy_files(env, ctx):
    source, dest = ctx["source_dir"], ctx["install_dir"]
    if os.path.isdir(dest) and same_path(source, dest):
        _seed_config(env, ctx)
        return "skipped", _tx(ctx, "copy.same")
    staging, old = dest + ".new", dest + ".old"
    try:
        _rmtree_strict(staging)
        _rmtree_strict(old)
    except OSError as e:
        return "failed", _tx(ctx, "copy.tmp_fail", in_use=_tx(ctx, "msg.in_use"), e=e)
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        os.makedirs(staging)
        for name in ("python", "app"):
            shutil.copytree(os.path.join(source, name), os.path.join(staging, name))
        shutil.copy2(os.path.join(source, "setup_app.py"), os.path.join(staging, "setup_app.py"))
    except OSError as e:
        shutil.rmtree(staging, ignore_errors=True)
        return "failed", _tx(ctx, "copy.fail", e=e)
    if os.path.lexists(dest):
        try:
            env.rename(dest, old)
        except OSError:
            shutil.rmtree(staging, ignore_errors=True)
            return "failed", _tx(ctx, "msg.in_use")
    try:
        env.rename(staging, dest)
    except OSError as e:
        if os.path.lexists(old) and not os.path.lexists(dest):
            try:
                env.rename(old, dest)  # put the previous install back
            except OSError:
                pass
        shutil.rmtree(staging, ignore_errors=True)
        return "failed", _tx(ctx, "copy.move_fail", e=e)
    shutil.rmtree(old, ignore_errors=True)
    _seed_config(env, ctx)
    return "ok", _tx(ctx, "copy.ok")


def _remove_legacy_lnk(env, ctx):
    """Delete the uninstall shortcut named by earlier versions. Returns 1 when it existed."""
    try:
        os.remove(os.path.join(env.start_menu_dir(), LEGACY_UNINSTALL_LNK))
        return 1
    except FileNotFoundError:
        return 0
    except OSError as e:
        ctx["log"](f"cannot delete legacy shortcut: {e}")
        return 0


def step_shortcuts(env, ctx):
    try:
        start_menu, desktop = env.start_menu_dir(), env.desktop_dir()
        for d in (start_menu, desktop):
            os.makedirs(d, exist_ok=True)
        _remove_legacy_lnk(env, ctx)
        items = shortcut_items(ctx["install_dir"], start_menu, desktop)
        rc, out = env.run_hidden(powershell_args(shortcut_script(items)))
    except Exception as e:
        return "warning", _tx(ctx, "lnk.fail_exc", e=e)
    missing = [lnk for lnk, *_rest in items if not os.path.exists(lnk)]
    if rc != 0 or missing:
        ctx["log"](f"shortcut powershell rc={rc} out={out!r} missing={missing}")
        return "warning", _tx(ctx, "lnk.fail")
    return "ok", _tx(ctx, "lnk.ok")


def _find_file(root, name):
    for folder, _dirs, files in os.walk(root):
        for f in files:
            if f.lower() == name.lower():
                return os.path.join(folder, f)
    return None


def _manual(env, ctx, reason_key):
    env.open_url(VBCABLE_PAGE)
    sep = "" if ctx.get("lang") in ("zh", "ja") else " "
    return "manual", _cat(_tx(ctx, reason_key), _tx(ctx, "manual.tail"), sep)


def step_vbcable(env, ctx):
    if env.cable_present():
        ctx["cable_ready"] = True
        return "skipped", _tx(ctx, "cable.already")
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
            return _manual(env, ctx, "cable.download_fail")
        try:
            extract_dir = os.path.join(tmp, "x")
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(extract_dir)
        except (zipfile.BadZipFile, OSError) as e:
            ctx["log"](f"extract failed: {e}")
            return _manual(env, ctx, "cable.zip_fail")
        exe = _find_file(extract_dir, VBCABLE_SETUP_EXE)
        if exe is None:
            return _manual(env, ctx, "cable.no_exe")
        rc = env.run_elevated_and_wait(exe, VBCABLE_ARGS)
        ctx["log"](f"vbcable setup rc={rc}")
        if rc == ELEVATION_DECLINED:
            return _manual(env, ctx, "cable.declined")
        if rc == ELEVATION_FAILED:
            return _manual(env, ctx, "cable.start_fail")
        for _ in range(CABLE_WAIT_POLLS):
            if env.cable_present():
                ctx["cable_ready"] = True
                return "ok", _tx(ctx, "cable.installed")
            env.sleep(POLL_INTERVAL)
        if env.cable_present():
            ctx["cable_ready"] = True
            return "ok", _tx(ctx, "cable.installed")
        if rc != 0:
            return "reboot", _cat(_tx(ctx, "cable.reboot"), _tx(ctx, "cable.reboot_code", rc=rc))
        return "reboot", _tx(ctx, "cable.reboot")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def step_launch(env, ctx):
    if not ctx.get("cable_ready"):
        return "skipped", _tx(ctx, "launch.skipped")
    env.launch_app(ctx["install_dir"])
    return "ok", _tx(ctx, "launch.ok")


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
            status, msg = "failed", _tx(ctx, "error.unexpected", e=e)
        results[sid] = (status, msg)
        report(sid, status, msg)
        if status == "failed":
            break
    return not any(s == "failed" for s, _ in results.values()), results


def _logged_report(report, log):
    def inner(sid, status, msg):
        if status != "running":
            log(f"step {sid}: {status} {getattr(msg, 'english', msg)}")
        if report is not None:
            report(sid, status, msg)

    return inner


def install(env, source_dir, report=None, log=None):
    """Run the install steps. Returns (ok, results)."""
    log = log or make_log(env)
    ctx = {"env": env, "source_dir": source_dir, "install_dir": env.install_dir(), "log": log, "lang": env.ui_language()}
    return _run_steps(INSTALL_STEPS, INSTALL_FUNCS, ctx, _logged_report(report, log))


# --------------------------------------------------------------------------- uninstall


def un_stop_running(env, ctx):
    return step_stop_running(env, ctx)


def un_autostart(env, ctx):
    env.set_autostart(ctx["install_dir"], False)
    return "ok", _tx(ctx, "un.autostart")


def un_shortcuts(env, ctx):
    removed = _remove_legacy_lnk(env, ctx)
    for lnk, *_rest in shortcut_items(ctx["install_dir"], env.start_menu_dir(), env.desktop_dir()):
        try:
            os.remove(lnk)
            removed += 1
        except FileNotFoundError:
            pass
        except OSError as e:
            ctx["log"](f"cannot delete {lnk}: {e}")
    return "ok", _tx(ctx, "un.lnk", n=removed)


def un_files(env, ctx):
    env.run_detached(delayed_delete_command(ctx["install_dir"]))
    return "ok", _tx(ctx, "un.files")


UNINSTALL_FUNCS = {
    "stop_running": un_stop_running,
    "autostart": un_autostart,
    "shortcuts": un_shortcuts,
    "files": un_files,
}


def uninstall(env, report=None, log=None):
    """Remove shortcuts, autostart and the install dir. VB-Cable and %APPDATA%\\PokerVoice stay. Returns (ok, results)."""
    log = log or make_log(env)
    ctx = {"env": env, "install_dir": env.install_dir(), "log": log, "lang": env.ui_language()}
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
    lang = env.ui_language()
    steps = UNINSTALL_STEPS if mode == "uninstall" else INSTALL_STEPS
    out = {"states": {sid: "pending" for sid, _ in steps}, "messages": {}, "errors": [], "final": "", "ok": False}

    root = tk.Tk()

    def on_cb_error(exc, val, tb):
        out["errors"].append("".join(traceback.format_exception(exc, val, tb)))
        log("tk callback error:\n" + out["errors"][-1])

    root.report_callback_exception = on_cb_error
    root.title(t(lang, "title.uninstall" if mode == "uninstall" else "title.install"))
    root.geometry("460x340")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    state_labels = {}
    for i, (sid, label_key) in enumerate(steps):
        ttk.Label(frame, text=t(lang, label_key)).grid(row=i, column=0, sticky="w", pady=1)
        lab = ttk.Label(frame, text=t(lang, STATE_KEYS["pending"]), width=10, anchor="e")
        lab.grid(row=i, column=1, sticky="e", pady=1)
        state_labels[sid] = lab
    frame.columnconfigure(0, weight=1)
    bar = ttk.Progressbar(frame, maximum=len(steps), mode="determinate")
    bar.grid(row=len(steps), column=0, columnspan=2, sticky="ew", pady=(10, 6))
    msg_var = tk.StringVar(value="")
    ttk.Label(frame, textvariable=msg_var, wraplength=430, justify="left").grid(
        row=len(steps) + 1, column=0, columnspan=2, sticky="nw")
    close_btn = ttk.Button(frame, text=t(lang, "ui.close"), command=root.destroy, state="disabled")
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
            events.put(("done", False, {"worker": ("failed", t(lang, "error.unexpected", e=e))}))

    def pump():
        try:
            while True:
                ev = events.get_nowait()
                if ev[0] == "step":
                    _k, sid, status, msg = ev
                    out["states"][sid] = status
                    out["messages"][sid] = msg
                    state_labels[sid].configure(text=t(lang, STATE_KEYS[status]) if status in STATE_KEYS else status)
                    done_count = sum(1 for s in out["states"].values() if s not in ("pending", "running"))
                    bar["value"] = done_count
                    if msg:
                        msg_var.set(msg)
                else:
                    _k, ok, results = ev
                    out["ok"] = ok
                    out["final"] = "\n".join(final_message(mode, ok, results, lang))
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

            messagebox.showerror("PokerVoice", t(env.ui_language(), "error.fatal", e=e, log=log_path(env)))
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
