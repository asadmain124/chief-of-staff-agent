"""The desktop app: start the local server, keep one copy running, and show a small window to open or quit it.

Used by `cos app` (no window, Ctrl+C to stop) and by the packaged Mac and Windows apps (a window with
Open, Show my files and Quit). Everything still runs on this computer only.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from .paths import app_home, ensure_home

DEFAULT_PORT = 8765
INSTANCE_FILE = "app-instance.json"


# ------------------------------------------------------------------------------------ environment
def tool_dirs() -> list[str]:
    """Folders where uv (uvx) and Node.js (npx) are usually installed. An app started from Finder or the
    Start menu does not get the PATH your terminal has, so the connectors would not be found without these."""
    home = Path.home()
    if sys.platform == "win32":
        env = os.environ
        dirs = [home / ".local" / "bin", home / ".cargo" / "bin",
                Path(env.get("PROGRAMFILES", r"C:\Program Files")) / "nodejs",
                Path(env.get("APPDATA", home / "AppData" / "Roaming")) / "npm",
                Path(env.get("LOCALAPPDATA", home / "AppData" / "Local")) / "Programs" / "nodejs"]
    else:
        dirs = [home / ".local" / "bin", home / ".cargo" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"),
                home / ".volta" / "bin"]
        nvm = sorted(glob.glob(str(home / ".nvm" / "versions" / "node" / "*" / "bin")))
        dirs += [Path(p) for p in nvm[-1:]]
    return [str(d) for d in dirs if d.is_dir()]


def prepare_environment() -> None:
    """Add the usual tool folders to PATH (after what is already there), and point Tk at its library files
    when Python runs from a virtual environment that cannot find them on its own."""
    current = os.environ.get("PATH", "").split(os.pathsep)
    extra = [d for d in tool_dirs() if d not in current]
    if extra:
        os.environ["PATH"] = os.pathsep.join([p for p in current if p] + extra)
    if not getattr(sys, "frozen", False) and "TCL_LIBRARY" not in os.environ:
        for name, var in (("tcl8.6", "TCL_LIBRARY"), ("tk8.6", "TK_LIBRARY")):
            candidate = Path(sys.base_prefix) / "lib" / name
            if candidate.is_dir():
                os.environ.setdefault(var, str(candidate))


def _log_to_file(home: Path) -> Path:
    """A windowed app has no console. Send output to a log file the user can find in their app folder."""
    logs = home / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / "app.log"
    if path.exists() and path.stat().st_size > 2_000_000:
        path.replace(logs / "app.previous.log")
    stream = open(path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream
    print(f"\n--- started {time.strftime('%Y-%m-%d %H:%M:%S')} ---", flush=True)
    return path


# ------------------------------------------------------------------------------------ one copy at a time
def _instance_path(home: Path) -> Path:
    return home / INSTANCE_FILE


def running_instance(home: Path) -> str | None:
    """The login link of a copy that is already running for this folder, or None."""
    try:
        info = json.loads(_instance_path(home).read_text(encoding="utf-8"))
        port, token = int(info["port"]), str(info["token"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    url = f"http://127.0.0.1:{port}/login?token={token}"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    try:
        urllib.request.build_opener(NoRedirect).open(url, timeout=2)
    except urllib.error.HTTPError as e:
        return url if e.code == 303 else None       # 303 to "/" means it accepted our token
    except (OSError, ValueError):
        return None
    return None


def _write_instance(home: Path, port: int, token: str) -> None:
    path = _instance_path(home)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"port": port, "token": token, "pid": os.getpid()}), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)       # holds the login token: readable by you only
    except OSError:
        pass
    tmp.replace(path)


def _clear_instance(home: Path, port: int) -> None:
    path = _instance_path(home)
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("port") == port:
            path.unlink()
    except (OSError, ValueError):
        pass


# ------------------------------------------------------------------------------------ the server
@dataclass
class Running:
    server: object
    url: str
    home: Path
    state: object

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        _clear_instance(self.home, self.port)


def start(home: Path, roles: str, data_dir: str, settings: str, port: int = DEFAULT_PORT) -> Running:
    """Start the server in a background thread. Uses another free port if `port` is taken."""
    from .app import AppState
    from .web import make_server
    ensure_home(home)
    state = AppState(roles, data_dir, settings)
    try:
        server, token = make_server(state, host="127.0.0.1", port=port)
    except OSError:
        server, token = make_server(state, host="127.0.0.1", port=0)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/login?token={token}"
    _write_instance(home, port, token)
    threading.Thread(target=server.serve_forever, name="cos-server", daemon=True).start()

    def background_check():
        while True:
            time.sleep(max(1, int(state.settings.get("sync_minutes", 15))) * 60)
            if state.pipe is not None and state.settings["delivery"] != "local":
                try:
                    state.sync_now()
                except Exception as e:
                    print(f"background check failed: {type(e).__name__}", flush=True)

    threading.Thread(target=background_check, name="cos-sync", daemon=True).start()
    return Running(server, url, home, state)


def show_folder(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606 - opens Explorer on the user's own folder
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


# ------------------------------------------------------------------------------------ front ends
def _stop_on_signals() -> None:
    """Treat SIGTERM (sent by the desktop shell or a service manager) like Ctrl+C, so shutdown is clean."""
    import signal

    def raise_interrupt(*_):
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGTERM, raise_interrupt)
    except (ValueError, OSError):   # not the main thread, or not supported here
        pass


def _exit_when_stdin_closes(running: Running) -> None:
    """Used by the desktop shell: when the app that started us goes away (even if it crashed), stop."""
    def watch():
        try:
            while sys.stdin.read(4096):
                pass
        except (OSError, ValueError):
            pass
        running.stop()
        os._exit(0)
    threading.Thread(target=watch, name="cos-parent-watch", daemon=True).start()


def run_console(running: Running, open_browser: bool) -> int:
    print(f"Chief of Staff is running. Files: {running.home}\nOpen: {running.url}\nPress Ctrl+C to stop.", flush=True)
    if open_browser:
        threading.Timer(0.5, webbrowser.open, [running.url]).start()
    _stop_on_signals()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        running.stop()
    return 0


def run_window(running: Running, open_browser: bool) -> int:
    """A small window: proof the app is running, and the place to open or stop it."""
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Chief of Staff")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=20)
    frame.grid()
    ttk.Label(frame, text="Chief of Staff is running", font=("TkDefaultFont", 15, "bold")).grid(columnspan=3, sticky="w")
    ttk.Label(frame, text=f"On this computer only, at 127.0.0.1:{running.port}.\n"
                          "It opens in your web browser. Closing this window stops it.",
              justify="left").grid(columnspan=3, sticky="w", pady=(6, 14))

    def open_app():
        webbrowser.open(running.url)

    def quit_app():
        root.destroy()

    ttk.Button(frame, text="Open Chief of Staff", command=open_app, default="active").grid(row=2, column=0, padx=(0, 8))
    ttk.Button(frame, text="Show my files", command=lambda: show_folder(running.home)).grid(row=2, column=1, padx=(0, 8))
    ttk.Button(frame, text="Quit", command=quit_app).grid(row=2, column=2)
    root.bind("<Return>", lambda _e: open_app())
    root.protocol("WM_DELETE_WINDOW", quit_app)
    if sys.platform == "darwin":
        # Clicking the Dock icon (or opening the app again) brings the window back and opens the browser.
        def reopen(*_):
            root.deiconify()
            root.lift()
            open_app()
        root.createcommand("::tk::mac::ReopenApplication", reopen)
        root.createcommand("::tk::mac::Quit", quit_app)
    if open_browser:
        root.after(400, open_app)
    root.lift()
    root.attributes("-topmost", True)
    root.after(300, lambda: root.attributes("-topmost", False))
    try:
        root.mainloop()
    finally:
        running.stop()
    print("Stopped.", flush=True)
    return 0


def launch(home: Path, roles: str, data_dir: str, settings: str, port: int = DEFAULT_PORT,
           open_browser: bool = True, window: bool = False, exit_with_stdin: bool = False) -> int:
    """Open the copy that is already running, or start one."""
    prepare_environment()
    existing = running_instance(home)
    if existing:
        print(f"Chief of Staff is already running. Files: {home}\nOpen: {existing}", flush=True)
        if open_browser:
            webbrowser.open(existing)
        return 0
    running = start(home, roles, data_dir, settings, port)
    if exit_with_stdin:
        _exit_when_stdin_closes(running)
    if window:
        try:
            return run_window(running, open_browser)
        except Exception as e:  # no display or no Tk: keep serving without a window
            print(f"No window available ({type(e).__name__}: {e}); running in the background.", flush=True)
    return run_console(running, open_browser)


def main(argv: list[str] | None = None) -> int:
    """Entry point of the packaged Mac and Windows apps."""
    ap = argparse.ArgumentParser(prog="chief-of-staff", description="Chief of Staff desktop app")
    ap.add_argument("--home", help="folder for roles, data and settings (default: your per-user app folder)")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-window", action="store_true", help="run without the window (prints the link instead)")
    ap.add_argument("--exit-with-stdin", action="store_true", help="stop when standard input closes (used by the desktop shell)")
    # macOS passes -psn_0_12345 to apps opened from Finder on older systems.
    args, _unknown = ap.parse_known_args(argv)
    home = Path(args.home).expanduser() if args.home else app_home()
    ensure_home(home)
    if (getattr(sys, "frozen", False) and not args.no_window) or sys.stdout is None:
        _log_to_file(home)
    return launch(home, str(home / "roles"), str(home / "data"), str(home / "cos.yaml"),
                  port=args.port, open_browser=not args.no_browser, window=not args.no_window,
                  exit_with_stdin=args.exit_with_stdin)


if __name__ == "__main__":
    sys.exit(main())
