"""PokerVoice background app: tray icon + optional window. Run with pythonw (no console)."""
import argparse
import os
import socket
import sys
import threading
import traceback
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import config as config_mod  # noqa: E402

SINGLE_INSTANCE_PORT = 47653  # fixed localhost port; whoever binds it first is the running instance


def log_path():
    return os.path.join(os.path.dirname(os.path.abspath(config_mod.config_path())), "pokervoice.log")


def log_exception(exc_type, exc, tb):
    """Append an uncaught exception to pokervoice.log next to the config file."""
    try:
        path = log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.datetime.now().isoformat(timespec='seconds')}\n")
            f.write("".join(traceback.format_exception(exc_type, exc, tb)))
    except Exception:
        pass


def install_excepthooks():
    sys.excepthook = log_exception
    threading.excepthook = lambda a: log_exception(a.exc_type, a.exc_value, a.exc_traceback)


def acquire_single_instance(port=SINGLE_INSTANCE_PORT):
    """Return a bound, listening socket (keep a reference for the process lifetime) or None when another instance runs."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        s.listen(5)
    except OSError:
        s.close()
        return None
    return s


def notify_running_instance(port=SINGLE_INSTANCE_PORT, timeout=1.0):
    """Second launch: ask the running instance to show its window. Returns False when nothing answers."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as c:
            c.sendall(b"show\n")
        return True
    except OSError:
        return False


def request_quit(port=SINGLE_INSTANCE_PORT, timeout=1.0):
    """Ask the running instance to exit. Returns False when nothing answers."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as c:
            c.sendall(b"quit\n")
        return True
    except OSError:
        return False


def serve_single_instance(sock, on_show, on_quit=None):
    """Accept connections on the guard socket in a daemon thread.

    A line starting with 'show' calls on_show(); a line starting with 'quit' calls on_quit() when given.
    """

    def loop():
        while True:
            try:
                conn, _addr = sock.accept()
            except OSError:
                return  # socket closed: shutting down
            try:
                conn.settimeout(1.0)
                data = conn.recv(64)
                if data.startswith(b"show"):
                    on_show()
                elif data.startswith(b"quit") and on_quit is not None:
                    on_quit()
            except Exception:
                pass
            finally:
                conn.close()

    t = threading.Thread(target=loop, name="single-instance", daemon=True)
    t.start()
    return t


def model_path():
    base = getattr(sys, "_MEIPASS", HERE)  # PyInstaller unpack dir when frozen
    return os.path.join(base, "sigh.onnx")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minimized", action="store_true", help="start with the window hidden")
    args = ap.parse_args(argv)
    install_excepthooks()
    port = SINGLE_INSTANCE_PORT
    guard = acquire_single_instance(port)
    if guard is None:
        notify_running_instance(port)  # whether or not it answers, this launch ends here without a window
        return
    try:
        import tkinter as tk

        import i18n
        from engine import Engine
        from gui import MainWindow
        from tray import Tray

        cfg = config_mod.load()
        i18n.set_language(cfg.language)
        engine = Engine(model_path(), cfg)
        engine.start()
        root = tk.Tk()
        root.report_callback_exception = log_exception
        ui = {}

        def save():
            config_mod.save(cfg)

        def quit_app():
            if ui.get("tray"):
                ui["tray"].stop()
            engine.stop()
            ui["win"].close()
            root.destroy()

        def toggle_bypass():
            on = not engine.bypass
            engine.set_bypass(on)
            ui["win"].bypass_var.set(on)

        win = ui["win"] = MainWindow(
            root, engine, cfg, save, quit_app,
            on_state=lambda k, s: ui["tray"].set_state(k, s) if ui.get("tray") else None,
            on_language=lambda: ui["tray"].refresh_language() if ui.get("tray") else None,
        )
        try:
            tray = Tray(root, win.show, win.toggle_power, toggle_bypass, quit_app)
            tray.start()
            ui["tray"] = tray
        except Exception:
            log_exception(*sys.exc_info())  # no tray: keep the window visible so the app stays reachable
        if (args.minimized or cfg.start_minimized) and ui.get("tray"):
            win.hide()
        serve_single_instance(guard, lambda: root.after(0, win.show), lambda: root.after(0, quit_app))
        root.mainloop()
    finally:
        guard.close()


if __name__ == "__main__":
    main()
