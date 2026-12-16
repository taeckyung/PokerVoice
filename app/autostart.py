"""Start-with-Windows via HKCU Run key. No-op on other platforms."""
import os
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "PokerVoice"


def _is_windows():
    return os.name == "nt"


def _winreg():
    import winreg  # lazy: only exists on Windows

    return winreg


def script_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "pokervoice_app.pyw")


def pythonw_path(executable=None):
    exe = executable or sys.executable
    folder, name = os.path.split(exe)
    return os.path.join(folder, "pythonw.exe") if name.lower() == "python.exe" else exe


def build_command(pythonw=None, script=None):
    return f'"{pythonw or pythonw_path()}" "{script or script_path()}" --minimized'


def set_autostart(enabled):
    """Create or remove the Run entry. Returns the resulting state (False everywhere but Windows)."""
    if not _is_windows():
        return False
    reg = _winreg()
    with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
        if enabled:
            reg.SetValueEx(key, VALUE_NAME, 0, reg.REG_SZ, build_command())
        else:
            try:
                reg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
    return bool(enabled)


def is_autostart():
    if not _is_windows():
        return False
    reg = _winreg()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_READ) as key:
            reg.QueryValueEx(key, VALUE_NAME)
        return True
    except OSError:
        return False
