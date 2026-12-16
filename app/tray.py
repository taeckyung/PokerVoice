"""System tray icon. pystray runs in its own thread; every UI action is handed to Tk via root.after(0, ...)."""
from __future__ import annotations

import pystray
from PIL import Image, ImageDraw

import viewmodel as vm

ICON_SIZE = 64
GRAY = "#8a8a8a"
TRAY_COLORS = {"pass": vm.state_color("pass"), "muted": vm.state_color("muted"), "off": GRAY, "bypass": GRAY, "error": GRAY}


def make_icon(color, size=ICON_SIZE):
    """Filled circle on a transparent background."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((4, 4, size - 4, size - 4), fill=color)
    return img


class Tray:
    def __init__(self, root, on_open, on_toggle, on_bypass, on_quit):
        self.root = root
        self._on_open, self._on_toggle, self._on_bypass, self._on_quit = on_open, on_toggle, on_bypass, on_quit
        self._key = "off"
        self._running = False
        self._bypass = False
        menu = pystray.Menu(
            pystray.MenuItem("창 열기", self._open, default=True),
            pystray.MenuItem(lambda item: "필터 끄기" if self._running else "필터 켜기", self._toggle),
            pystray.MenuItem("바이패스", self._bypass_click, checked=lambda item: self._bypass),
            pystray.MenuItem("종료", self._quit),
        )
        self.icon = pystray.Icon("pokervoice", make_icon(TRAY_COLORS[self._key]), "PokerVoice", menu)

    def _post(self, fn):
        self.root.after(0, fn)

    def _open(self, icon=None, item=None):
        self._post(self._on_open)

    def _toggle(self, icon=None, item=None):
        self._post(self._on_toggle)

    def _bypass_click(self, icon=None, item=None):
        self._post(self._on_bypass)

    def _quit(self, icon=None, item=None):
        self._post(self._on_quit)

    def set_state(self, key, snap=None):
        """Called from the Tk thread every refresh; touches the icon only when the state changes."""
        if snap is not None:
            running, bypass = bool(snap.get("running")), bool(snap.get("bypass"))
            if (running, bypass) != (self._running, self._bypass):
                self._running, self._bypass = running, bypass
                self._update_menu()  # pystray re-reads dynamic text / checked only on update_menu()
        if key == self._key:
            return
        self._key = key
        self.icon.icon = make_icon(TRAY_COLORS[key])

    def _update_menu(self):
        try:
            self.icon.update_menu()
        except Exception:
            pass  # icon not running yet or backend without menu refresh

    def start(self):
        self.icon.run_detached()

    def stop(self):
        try:
            self.icon.stop()
        except Exception:
            pass
