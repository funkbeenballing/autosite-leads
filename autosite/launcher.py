"""Open AutoSite as a desktop-style app and make Windows shortcuts for it.

`autosite app` starts the local web server (127.0.0.1 only) and opens it in
an Edge or Chrome "app window" (no tabs or address bar). If the server is
already running, it just opens another window. `autosite shortcut` writes
"AutoSite Leads" shortcuts on the Desktop and in the Start Menu, with the
Ctrl+Alt+L hotkey, through PowerShell's WScript.Shell.
"""

from __future__ import annotations

import base64
import json
import ntpath
import os
import shutil
import socket
import subprocess
import sys
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable, Mapping

from autosite.config import PROJECT_ROOT

APP_NAME = "AutoSite Leads"
DEFAULT_PORT = 8765
HOTKEY = "CTRL+ALT+L"
WINDOW_SIZE = "1280,860"
ICON_PATH = Path(__file__).resolve().parent / "web" / "static" / "autosite.ico"

# Edge first: it ships with every Windows 10/11 install.
_WINDOWS_BROWSERS = [
    ("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"),
    ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
    ("LOCALAPPDATA", r"Microsoft\Edge\Application\msedge.exe"),
    ("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
    ("ProgramFiles(x86)", r"Google\Chrome\Application\chrome.exe"),
    ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe"),
]
_PATH_BROWSERS = ["msedge", "microsoft-edge", "microsoft-edge-stable", "chrome",
                  "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]


# ---------------------------------------------------------------- browser

def find_browser(env: Mapping[str, str] | None = None,
                 exists: Callable[[str], bool] | None = None,
                 which: Callable[[str], str | None] | None = None) -> str | None:
    """Path to msedge.exe or chrome.exe (or a Chromium on PATH), else None."""
    env = os.environ if env is None else env
    exists = exists or os.path.exists
    which = which or shutil.which
    for var, rel in _WINDOWS_BROWSERS:
        base = env.get(var)
        if base:
            candidate = ntpath.join(base, rel)
            if exists(candidate):
                return candidate
    for name in _PATH_BROWSERS:
        found = which(name)
        if found:
            return found
    return None


def browser_profile_dir(env: Mapping[str, str] | None = None) -> str:
    """A separate browser profile, so the app opens as its own window."""
    env = os.environ if env is None else env
    local = env.get("LOCALAPPDATA")
    if local:
        return ntpath.join(local, "AutoSite", "browser")
    return str(Path.home() / ".autosite" / "browser")


def app_window_command(browser: str, url: str, profile_dir: str) -> list[str]:
    return [browser, f"--app={url}", f"--user-data-dir={profile_dir}",
            f"--window-size={WINDOW_SIZE}", "--no-first-run",
            "--no-default-browser-check"]


def open_app_window(url: str, *, browser: str | None = None,
                    popen: Callable = subprocess.Popen,
                    open_tab: Callable[[str], object] = webbrowser.open) -> str:
    """Open url as an app window. Returns "app" or "browser" (the fallback)."""
    browser = browser or find_browser()
    if browser:
        profile = browser_profile_dir()
        try:
            os.makedirs(profile, exist_ok=True)
            popen(app_window_command(browser, url, profile),
                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL)
            return "app"
        except OSError as e:
            print(f"Couldn't start {browser} ({e}); opening your default browser.")
    open_tab(url)
    return "browser"


# ---------------------------------------------------------------- server

def server_alive(port: int, timeout: float = 1.0) -> bool:
    """True when an AutoSite server answers /api/health on 127.0.0.1:port."""
    # No proxy: this is always a loopback request.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("app") == "autosite"


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def app_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/"


PORT_SPAN = 11          # 8765..8775


def port_file(env: Mapping[str, str] | None = None) -> Path:
    """Where the chosen port is remembered between launches."""
    env = os.environ if env is None else env
    local = env.get("LOCALAPPDATA")
    base = Path(local) / "AutoSite" if local else Path.home() / ".autosite"
    return base / "port"


def read_saved_port() -> int | None:
    try:
        n = int(port_file().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return n if 1024 <= n <= 65535 else None


def save_port(port: int) -> None:
    try:
        path = port_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(int(port)), encoding="utf-8")
    except OSError:
        pass    # remembering the port is a nicety


def candidate_ports(preferred: int, saved: int | None) -> list[int]:
    """Saved port first, then the preferred one, then the next ten."""
    order = [saved, preferred, *range(DEFAULT_PORT, DEFAULT_PORT + PORT_SPAN)]
    out: list[int] = []
    for p in order:
        if p and p not in out:
            out.append(p)
    return out


def run_app(settings, port: int = DEFAULT_PORT, open_window: bool = True, *,
            alive: Callable[[int], bool] = server_alive,
            is_free: Callable[[int], bool] = port_free,
            opener: Callable[[str], object] = open_app_window,
            serve: Callable | None = None,
            saved_port: Callable[[], int | None] = read_saved_port,
            remember: Callable[[int], None] = save_port) -> int:
    """Open the app, starting the local server unless one is already running.

    Tries the remembered port, then 8765..8775: reuse the first one where
    AutoSite answers, otherwise start on the first free one.
    """
    ports = candidate_ports(port, saved_port())
    running = next((p for p in ports if alive(p)), None)
    if running is not None:
        remember(running)
        url = app_url(running)
        print(f"AutoSite is already running at {url}")
        if open_window:
            opener(url)
        return 0
    chosen = next((p for p in ports if is_free(p)), None)
    if chosen is None:
        chosen = free_port()
    if chosen != port:
        print(f"Port {port} is busy; using {chosen} instead.")
    port = chosen
    remember(port)
    if serve is None:
        from autosite.web.server import serve  # lazy: keeps the CLI light

    def on_ready(url: str) -> None:
        print(f"AutoSite is running at {url}  (Ctrl+C to stop)")
        if open_window:
            opener(url)

    # The server opens nothing itself: on_ready does. With a window, closing
    # it stops the server a few seconds later (and an idle timeout backs that up).
    serve(settings, port=port, open_window=False, idle_exit=open_window,
          on_ready=on_ready)
    return 0


def log_path() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) / "AutoSite" if local else Path.home() / ".autosite"
    return base / "app.log"


def redirect_output_if_windowless() -> Path | None:
    """Under pythonw there is no console; send output to a log file instead."""
    if sys.stdout is not None and sys.stderr is not None:
        return None
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path, "a", encoding="utf-8", buffering=1)
    except OSError:
        return None
    sys.stdout = sys.stderr = f
    return path


# ---------------------------------------------------------------- shortcuts

def ps_quote(value: str | os.PathLike) -> str:
    """A PowerShell single-quoted string literal.

    PowerShell also treats the curly quotes U+2018..U+201B as single quotes,
    so those are doubled too.
    """
    out = []
    for ch in str(value):
        out.append(ch)
        if ch in "'\u2018\u2019\u201a\u201b":
            out.append(ch)
    return "'" + "".join(out) + "'"


def build_shortcut_ps(lnk_path: str, target: str, args: str, workdir: str,
                      icon: str | None, hotkey: str | None = HOTKEY,
                      description: str = "Find local businesses with no website",
                      special_folder: str | None = None) -> str:
    """PowerShell that writes one .lnk with WScript.Shell.

    With special_folder (e.g. 'Desktop', 'Programs'), lnk_path is a file name
    inside that folder, looked up by [Environment]::GetFolderPath so a
    OneDrive-redirected Desktop works.
    """
    if special_folder:
        path_expr = (f"Join-Path ([Environment]::GetFolderPath({ps_quote(special_folder)})) "
                     f"{ps_quote(lnk_path)}")
    else:
        path_expr = ps_quote(lnk_path)
    lines = [
        "$ErrorActionPreference = 'Stop'",
        f"$path = {path_expr}",
        "New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path) | Out-Null",
        "$shell = New-Object -ComObject WScript.Shell",
        "$s = $shell.CreateShortcut($path)",
        f"$s.TargetPath = {ps_quote(target)}",
        f"$s.Arguments = {ps_quote(args)}",
        f"$s.WorkingDirectory = {ps_quote(workdir)}",
        f"$s.Description = {ps_quote(description)}",
        "$s.WindowStyle = 1",
    ]
    if icon:
        lines.append(f"$s.IconLocation = {ps_quote(str(icon) + ',0')}")
    if hotkey:
        lines.append(f"$s.Hotkey = {ps_quote(hotkey)}")
    lines += ["$s.Save()", "Write-Output $path"]
    return "\n".join(lines) + "\n"


def python_target(executable: str | None = None,
                  exists: Callable[[str], bool] | None = None) -> str:
    """pythonw.exe beside the running interpreter (no console window)."""
    exe = executable or sys.executable
    exists = exists or os.path.exists
    pathmod = ntpath if "\\" in exe else os.path
    folder, join = pathmod.dirname(exe), pathmod.join
    for name in ("pythonw.exe", "python.exe"):
        candidate = join(folder, name)
        if exists(candidate):
            return candidate
    return exe


def shortcut_scripts(desktop: bool = True, start_menu: bool = True, *,
                     target: str | None = None, workdir: str | None = None,
                     icon: str | None = None) -> list[str]:
    """One PowerShell script per shortcut. Only the first gets the hotkey,
    because Windows can't reliably share one hotkey between two shortcuts."""
    target = target or python_target()
    workdir = workdir or str(PROJECT_ROOT if (PROJECT_ROOT / "pyproject.toml").is_file()
                             else Path.home())
    if icon is None and ICON_PATH.is_file():
        icon = str(ICON_PATH)
    folders = [f for f, on in (("Desktop", desktop), ("Programs", start_menu)) if on]
    return [build_shortcut_ps(f"{APP_NAME}.lnk", target, "-m autosite app", workdir,
                              icon, hotkey=HOTKEY if i == 0 else None,
                              special_folder=folder)
            for i, folder in enumerate(folders)]


def powershell_command(script: str) -> list[str]:
    # -EncodedCommand (UTF-16LE base64) survives non-ASCII user names and
    # avoids the line-by-line quirks of "-Command -" on stdin.
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-EncodedCommand", encoded]


def create_shortcuts(desktop: bool = True, start_menu: bool = True, *,
                     platform: str = sys.platform, run: Callable = subprocess.run) -> int:
    """Write the shortcuts on Windows. Returns a process exit code."""
    if not (desktop or start_menu):
        print("Nothing to do: both --no-desktop and --no-start-menu were given.")
        return 2
    scripts = shortcut_scripts(desktop, start_menu)
    if not platform.startswith("win"):
        print("Shortcuts are only made on Windows. On Windows this would run:")
        for script in scripts:
            print(script)
        print("Here you can start the app with:  python -m autosite app")
        return 1
    status = 0
    for script in scripts:
        try:
            r = run(powershell_command(script), capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"Couldn't run PowerShell: {e}")
            return 1
        if r.returncode == 0:
            print(f"Created {(r.stdout or '').strip()}")
        else:
            print(f"PowerShell failed: {(r.stderr or r.stdout or '').strip()}")
            status = 1
    if status == 0:
        print(f"Double-click \"{APP_NAME}\" or press Ctrl+Alt+L to open the app.")
    return status
