"""Launcher, shortcut, config root and new CLI commands. No network, no
real browser, no real PowerShell."""

from __future__ import annotations

import base64
import io
import sys
import types
from pathlib import Path

import pytest

from autosite import cli, config, launcher


@pytest.fixture(autouse=True)
def _private_port_file(tmp_path, monkeypatch):
    """Never read or write the real remembered-port file."""
    monkeypatch.setattr(launcher, "port_file", lambda env=None: tmp_path / "AutoSiteHome" / "port")


# ---------------------------------------------------------------- PowerShell

def test_ps_quote_doubles_single_and_curly_quotes():
    assert launcher.ps_quote("plain") == "'plain'"
    assert launcher.ps_quote("O'Brien") == "'O''Brien'"
    assert launcher.ps_quote("it\u2019s") == "'it\u2019\u2019s'"
    assert launcher.ps_quote("$env:X `n") == "'$env:X `n'"  # no expansion in '...'


def test_build_shortcut_ps_quotes_paths_with_spaces_and_apostrophes():
    script = launcher.build_shortcut_ps(
        r"C:\Users\Alex\Desktop\AutoSite Leads.lnk",
        r"C:\Users\Alex\1 Projects\Bob's Autosite\.venv\Scripts\pythonw.exe",
        "-m autosite app",
        r"C:\Users\Alex\1 Projects\Bob's Autosite",
        r"C:\Users\Alex\1 Projects\Bob's Autosite\autosite\web\static\autosite.ico",
    )
    assert "$path = 'C:\\Users\\Alex\\Desktop\\AutoSite Leads.lnk'" in script
    assert ("$s.TargetPath = 'C:\\Users\\Alex\\1 Projects\\Bob''s Autosite"
            "\\.venv\\Scripts\\pythonw.exe'") in script
    assert "$s.Arguments = '-m autosite app'" in script
    assert "$s.WorkingDirectory = 'C:\\Users\\Alex\\1 Projects\\Bob''s Autosite'" in script
    assert "autosite.ico,0'" in script
    assert "$s.Hotkey = 'CTRL+ALT+L'" in script
    assert "New-Object -ComObject WScript.Shell" in script
    assert "$s.CreateShortcut($path)" not in script  # it's on $shell
    assert "$shell.CreateShortcut($path)" in script
    assert script.rstrip().splitlines()[-2] == "$s.Save()"
    assert "$ErrorActionPreference = 'Stop'" in script


def test_build_shortcut_ps_special_folder_and_no_hotkey_or_icon():
    script = launcher.build_shortcut_ps("AutoSite Leads.lnk", "py.exe", "-m autosite app",
                                        "C:\\x", None, hotkey=None, special_folder="Desktop")
    assert ("$path = Join-Path ([Environment]::GetFolderPath('Desktop')) "
            "'AutoSite Leads.lnk'") in script
    assert "Hotkey" not in script
    assert "IconLocation" not in script


def test_shortcut_scripts_hotkey_only_on_first():
    scripts = launcher.shortcut_scripts(True, True, target="C:\\py\\pythonw.exe",
                                        workdir="C:\\proj", icon="C:\\i.ico")
    assert len(scripts) == 2
    assert "GetFolderPath('Desktop')" in scripts[0] and "CTRL+ALT+L" in scripts[0]
    assert "GetFolderPath('Programs')" in scripts[1] and "Hotkey" not in scripts[1]
    only_menu = launcher.shortcut_scripts(False, True, target="t", workdir="w", icon="i")
    assert len(only_menu) == 1 and "Programs" in only_menu[0] and "CTRL+ALT+L" in only_menu[0]


def test_powershell_command_encodes_utf16():
    cmd = launcher.powershell_command("Write-Output 'Zoë'\n")
    assert cmd[:2] == ["powershell", "-NoProfile"]
    assert "Bypass" in cmd
    decoded = base64.b64decode(cmd[-1]).decode("utf-16-le")
    assert decoded == "Write-Output 'Zoë'\n"


def test_create_shortcuts_runs_powershell_on_windows(capsys):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="C:\\Desk\\AutoSite Leads.lnk\n",
                                     stderr="")

    assert launcher.create_shortcuts(True, True, platform="win32", run=fake_run) == 0
    assert len(calls) == 2
    script = base64.b64decode(calls[0][-1]).decode("utf-16-le")
    assert "$s.Arguments = '-m autosite app'" in script
    assert "Created C:\\Desk\\AutoSite Leads.lnk" in capsys.readouterr().out


def test_create_shortcuts_reports_failure():
    def fake_run(cmd, **kw):
        return types.SimpleNamespace(returncode=1, stdout="", stderr="boom")
    assert launcher.create_shortcuts(True, False, platform="win32", run=fake_run) == 1


def test_create_shortcuts_non_windows_prints_and_fails_gracefully(capsys):
    def no_run(*a, **kw):
        raise AssertionError("must not run PowerShell off Windows")
    assert launcher.create_shortcuts(platform="linux", run=no_run) == 1
    out = capsys.readouterr().out
    assert "only made on Windows" in out and "WScript.Shell" in out
    assert launcher.create_shortcuts(False, False, platform="win32", run=no_run) == 2


def test_python_target_prefers_pythonw():
    exe = r"C:\proj\.venv\Scripts\python.exe"
    have = {r"C:\proj\.venv\Scripts\pythonw.exe", exe}
    assert launcher.python_target(exe, exists=have.__contains__) == \
        r"C:\proj\.venv\Scripts\pythonw.exe"
    assert launcher.python_target(exe, exists={exe}.__contains__) == exe
    assert launcher.python_target("/usr/bin/python3", exists=lambda p: False) == "/usr/bin/python3"


# ---------------------------------------------------------------- browser

WIN_ENV = {
    "ProgramFiles": r"C:\Program Files",
    "ProgramFiles(x86)": r"C:\Program Files (x86)",
    "LOCALAPPDATA": r"C:\Users\Alex\AppData\Local",
}


def test_find_browser_prefers_edge():
    edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    found = launcher.find_browser(WIN_ENV, exists={edge, chrome}.__contains__,
                                  which=lambda n: None)
    assert found == edge


def test_find_browser_chrome_in_local_appdata():
    chrome = r"C:\Users\Alex\AppData\Local\Google\Chrome\Application\chrome.exe"
    assert launcher.find_browser(WIN_ENV, exists={chrome}.__contains__,
                                 which=lambda n: None) == chrome


def test_find_browser_falls_back_to_path_then_none():
    found = launcher.find_browser({}, exists=lambda p: False,
                                  which=lambda n: "/usr/bin/chromium" if n == "chromium" else None)
    assert found == "/usr/bin/chromium"
    assert launcher.find_browser({}, exists=lambda p: False, which=lambda n: None) is None


def test_find_browser_uses_real_os_path_exists(monkeypatch):
    edge = r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"
    monkeypatch.setattr(launcher.os.path, "exists", lambda p: p == edge)
    env = {"ProgramFiles": r"C:\Program Files"}
    assert launcher.find_browser(env, which=lambda n: None) == edge


def test_browser_profile_dir():
    assert launcher.browser_profile_dir(WIN_ENV) == \
        r"C:\Users\Alex\AppData\Local\AutoSite\browser"
    assert launcher.browser_profile_dir({}).endswith(str(Path(".autosite") / "browser"))


def test_open_app_window_uses_app_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(launcher, "browser_profile_dir", lambda env=None: str(tmp_path / "b"))
    launched = []
    tabs = []
    how = launcher.open_app_window("http://127.0.0.1:8765/", browser="msedge.exe",
                                   popen=lambda cmd, **kw: launched.append(cmd),
                                   open_tab=tabs.append)
    assert how == "app" and not tabs
    cmd = launched[0]
    assert cmd[0] == "msedge.exe"
    assert "--app=http://127.0.0.1:8765/" in cmd
    assert f"--user-data-dir={tmp_path / 'b'}" in cmd
    assert "--window-size=1280,860" in cmd


def test_open_app_window_falls_back_to_webbrowser(monkeypatch):
    monkeypatch.setattr(launcher, "find_browser", lambda *a, **k: None)
    tabs = []
    assert launcher.open_app_window("http://x/", open_tab=tabs.append) == "browser"
    assert tabs == ["http://x/"]

    def broken(cmd, **kw):
        raise OSError("nope")
    tabs.clear()
    assert launcher.open_app_window("http://y/", browser="b", popen=broken,
                                    open_tab=tabs.append) == "browser"
    assert tabs == ["http://y/"]


# ---------------------------------------------------------------- run_app

def test_run_app_when_alive_opens_window_only():
    opened = []

    def no_serve(*a, **k):
        raise AssertionError("must not start a second server")
    assert launcher.run_app(None, 8765, alive=lambda p: True, opener=opened.append,
                            serve=no_serve) == 0
    assert opened == ["http://127.0.0.1:8765/"]


def test_run_app_starts_server_with_idle_exit():
    calls, opened = [], []

    def fake_serve(settings, port, open_window, idle_exit, on_ready):
        calls.append((settings, port, open_window, idle_exit))
        on_ready(f"http://127.0.0.1:{port}/")
    launcher.run_app("S", 8765, alive=lambda p: False, is_free=lambda p: True,
                     opener=opened.append, serve=fake_serve)
    assert calls == [("S", 8765, False, True)]
    assert opened == ["http://127.0.0.1:8765/"]


def test_run_app_no_window_and_busy_port(monkeypatch):
    calls, opened = [], []
    monkeypatch.setattr(launcher, "free_port", lambda: 50123)

    def fake_serve(settings, port, open_window, idle_exit, on_ready):
        calls.append((port, idle_exit))
        on_ready(f"http://127.0.0.1:{port}/")
    launcher.run_app("S", 8765, open_window=False, alive=lambda p: False,
                     is_free=lambda p: False, opener=opened.append, serve=fake_serve)
    assert calls == [(50123, False)]
    assert opened == []


def test_run_app_lazy_imports_web_server(monkeypatch):
    seen = []
    fake = types.ModuleType("autosite.web.server")
    fake.serve = lambda settings, **kw: seen.append(kw["port"])
    pkg = types.ModuleType("autosite.web")
    pkg.server = fake
    monkeypatch.setitem(sys.modules, "autosite.web", pkg)
    monkeypatch.setitem(sys.modules, "autosite.web.server", fake)
    launcher.run_app("S", 9999, open_window=False, alive=lambda p: False,
                     is_free=lambda p: True)
    assert seen == [9999]


def test_server_alive_false_when_nothing_listens():
    assert launcher.server_alive(launcher.free_port(), timeout=0.5) is False


def test_redirect_output_if_windowless(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, "log_path", lambda: tmp_path / "AutoSite" / "app.log")
    assert launcher.redirect_output_if_windowless() is None  # pytest has stdout
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    path = launcher.redirect_output_if_windowless()
    assert path == tmp_path / "AutoSite" / "app.log"
    print("hello log")
    sys.stdout.close()
    assert "hello log" in path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- config

def test_base_dir_prefers_cwd_env_then_project_root(tmp_path):
    cwd, root = tmp_path / "cwd", tmp_path / "root"
    cwd.mkdir(); root.mkdir()
    (root / "pyproject.toml").write_text("")
    assert config.base_dir(cwd, root) == root
    (cwd / ".env").write_text("")
    assert config.base_dir(cwd, root) == cwd
    (cwd / ".env").unlink()
    (root / "pyproject.toml").unlink()
    assert config.base_dir(cwd, root) == cwd


def test_project_root_is_repo():
    assert (config.PROJECT_ROOT / "pyproject.toml").is_file()
    assert (config.PROJECT_ROOT / "autosite" / "config.py").is_file()


def test_settings_from_elsewhere_use_project_root(monkeypatch, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "pyproject.toml").write_text("")
    (root / ".env").write_text("\ufeffPLACES_DAILY_LIMIT=7\nAUTOSITE_DB=data/other.db\n",
                               encoding="utf-8")
    elsewhere = tmp_path / "System32"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setattr(config, "PROJECT_ROOT", root)
    for k in ("AUTOSITE_DB", "PLACES_DAILY_LIMIT", "GOOGLE_PLACES_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    s = config.Settings.from_env()
    assert s.daily_limit == 7  # .env with a Notepad BOM still parses
    assert s.db_path == root / "data" / "other.db"


def test_settings_default_db_and_absolute_override(monkeypatch, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "pyproject.toml").write_text("")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "PROJECT_ROOT", root)
    monkeypatch.delenv("AUTOSITE_DB", raising=False)
    assert config.Settings.from_env().db_path == root / "data" / "leads.db"
    monkeypatch.setenv("AUTOSITE_DB", str(tmp_path / "abs.db"))
    assert config.Settings.from_env().db_path == tmp_path / "abs.db"


# ---------------------------------------------------------------- CLI

def test_parser_has_new_subcommands():
    p = cli.build_parser()
    a = p.parse_args(["app"])
    assert a.func is cli.cmd_app and a.port == 8765 and a.no_window is False
    a = p.parse_args(["app", "--port", "9000", "--no-window"])
    assert a.port == 9000 and a.no_window
    a = p.parse_args(["shortcut", "--no-desktop"])
    assert a.func is cli.cmd_shortcut and a.no_desktop and not a.no_start_menu
    a = p.parse_args(["search", "Chicago restaurants without websites"])
    assert a.func is cli.cmd_search and a.query.startswith("Chicago")
    a = p.parse_args(["export", "--format", "xlsx"])
    assert a.format == "xlsx"
    # old commands unchanged
    a = p.parse_args(["find", "--niche", "auto repair", "--city", "Milwaukee, WI"])
    assert a.func is cli.cmd_find and a.source == "auto"


@pytest.mark.parametrize("out,fmt,want", [
    ("exports/leads.csv", None, "csv"),
    ("exports/leads.xlsx", None, "xlsx"),
    ("exports/LEADS.XLSX", None, "xlsx"),
    ("exports/leads", None, "csv"),
    ("exports/leads.csv", "xlsx", "xlsx"),
])
def test_export_format_inference(out, fmt, want):
    assert cli.export_format(out, fmt) == want


def _fake_export_module(monkeypatch):
    fake = types.ModuleType("autosite.export")
    fake.calls = []

    def write_csv(rows, fileobj, columns=None):
        fake.calls.append(("csv", list(rows)))
        fileobj.write("name\n" + "".join(r["name"] + "\n" for r in rows))

    def xlsx_bytes(rows, columns=None, sheet="Leads"):
        fake.calls.append(("xlsx", list(rows)))
        return b"PK-fake"
    fake.write_csv, fake.xlsx_bytes = write_csv, xlsx_bytes
    import autosite
    monkeypatch.setitem(sys.modules, "autosite.export", fake)
    monkeypatch.setattr(autosite, "export", fake, raising=False)
    return fake


def _seed_db(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOSITE_DB", str(tmp_path / "x.db"))
    from autosite import db
    conn = db.connect(tmp_path / "x.db")
    db.init_db(conn)
    conn.execute("INSERT INTO leads (name, status, source, created_at, updated_at) "
                 "VALUES ('Joe''s Diner', 'qualified', 'osm', '2026-01-01', '2026-01-01')")
    conn.commit()
    conn.close()


def test_export_writes_xlsx_by_extension(monkeypatch, tmp_path, capsys):
    fake = _fake_export_module(monkeypatch)
    _seed_db(monkeypatch, tmp_path)
    assert cli.main(["export", "--out", str(tmp_path / "out" / "leads.xlsx")]) == 0
    assert (tmp_path / "out" / "leads.xlsx").read_bytes() == b"PK-fake"
    assert fake.calls[0][0] == "xlsx"
    assert fake.calls[0][1][0]["name"] == "Joe's Diner"
    assert "Wrote 1 leads" in capsys.readouterr().out


def test_export_format_flag_fixes_extension(monkeypatch, tmp_path):
    fake = _fake_export_module(monkeypatch)
    _seed_db(monkeypatch, tmp_path)
    assert cli.main(["export", "--status", "qualified", "--format", "xlsx",
                     "--out", str(tmp_path / "leads.csv")]) == 0
    assert (tmp_path / "leads.xlsx").is_file()
    assert cli.main(["export", "--out", str(tmp_path / "leads.csv")]) == 0
    assert "Joe's Diner" in (tmp_path / "leads.csv").read_text(encoding="utf-8")
    assert [c[0] for c in fake.calls] == ["xlsx", "csv"]


def test_search_command_uses_nlq_and_service(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOSITE_DB", str(tmp_path / "x.db"))
    parsed = types.SimpleNamespace(niche="restaurant", city="Chicago, IL", website="none",
                                   require_phone=False, source="auto", warnings=[])
    nlq = types.ModuleType("autosite.nlq")
    nlq.parse_query = lambda text: parsed
    service = types.ModuleType("autosite.service")
    got = {}

    def run_search(conn, settings, p, **kw):
        got["parsed"] = p
        return {"source": "osm", "area": "Chicago, IL", "found": 12, "new": 10,
                "updated": 2, "qualified": 8, "has_website": 3, "disqualified": 1,
                "stopped_early": None, "note": "OSM leads are unverified."}
    service.run_search = run_search
    import autosite
    for name, mod in (("nlq", nlq), ("service", service)):
        monkeypatch.setitem(sys.modules, f"autosite.{name}", mod)
        monkeypatch.setattr(autosite, name, mod, raising=False)
    assert cli.main(["search", "Chicago restaurants without websites",
                     "--source", "osm"]) == 0
    assert got["parsed"].source == "osm"
    out = capsys.readouterr().out
    assert "Found 12" in out and "8 without a website" in out and "unverified" in out


def test_search_command_needs_niche_and_city(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOSITE_DB", str(tmp_path / "x.db"))
    nlq = types.ModuleType("autosite.nlq")
    nlq.parse_query = lambda text: types.SimpleNamespace(
        niche="restaurant", city=None, website="none", require_phone=False,
        source="auto", warnings=["I couldn't find a city"])
    service = types.ModuleType("autosite.service")
    import autosite
    for name, mod in (("nlq", nlq), ("service", service)):
        monkeypatch.setitem(sys.modules, f"autosite.{name}", mod)
        monkeypatch.setattr(autosite, name, mod, raising=False)
    assert cli.main(["search", "restaurants"]) == 2
    captured = capsys.readouterr()
    assert "couldn't find a city" in captured.out
    assert "business type and a city" in captured.err


def test_app_and_shortcut_commands_call_launcher(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOSITE_DB", str(tmp_path / "x.db"))
    seen = {}
    monkeypatch.setattr(launcher, "run_app",
                        lambda settings, port, open_window: seen.update(app=(port, open_window)) or 0)
    monkeypatch.setattr(launcher, "create_shortcuts",
                        lambda desktop, start_menu: seen.update(sc=(desktop, start_menu)) or 0)
    assert cli.main(["app", "--port", "9001", "--no-window"]) == 0
    assert cli.main(["shortcut", "--no-start-menu"]) == 0
    assert seen == {"app": (9001, False), "sc": (True, False)}


def test_icon_is_a_valid_multi_size_ico():
    import struct
    data = launcher.ICON_PATH.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1) and count >= 4
    sizes = {data[6 + 16 * i] or 256 for i in range(count)}
    assert {16, 32, 48, 256} <= sizes


def test_bat_launcher_uses_project_folder():
    bat = (config.PROJECT_ROOT / "AutoSite.bat").read_text()
    assert 'cd /d "%~dp0"' in bat
    assert ".venv\\Scripts\\pythonw.exe" in bat and "-m autosite app" in bat


# ---------------------------------------------------------------- ports

def test_port_file_location(tmp_path):
    assert launcher.port_file({"LOCALAPPDATA": str(tmp_path)}).name == "port"
    assert "AutoSite" in str(launcher.port_file({"LOCALAPPDATA": str(tmp_path)}))


def test_candidate_ports_saved_first_and_deduped():
    got = launcher.candidate_ports(8765, 8770)
    assert got[:2] == [8770, 8765] and got.count(8770) == 1
    assert got[-1] == 8775 and len(got) == 11
    assert launcher.candidate_ports(9000, None)[0] == 9000


def test_run_app_reuses_running_server_on_a_later_port():
    opened, remembered = [], []

    def no_serve(*a, **k):
        raise AssertionError("must not start a second server")
    launcher.run_app(None, 8765, alive=lambda p: p == 8768, opener=opened.append,
                     serve=no_serve, remember=remembered.append)
    assert opened == ["http://127.0.0.1:8768/"] and remembered == [8768]


def test_run_app_takes_first_free_port_in_order():
    calls = []

    def fake_serve(settings, port, open_window, idle_exit, on_ready):
        calls.append(port)
    launcher.run_app("S", 8765, alive=lambda p: False, is_free=lambda p: p >= 8767,
                     opener=lambda u: None, serve=fake_serve, remember=lambda p: None)
    assert calls == [8767]


def test_run_app_checks_saved_port_first():
    opened = []
    launcher.run_app(None, 8765, alive=lambda p: p in (8765, 8771), opener=opened.append,
                     serve=None, saved_port=lambda: 8771, remember=lambda p: None)
    assert opened == ["http://127.0.0.1:8771/"]


def test_saved_port_round_trip(tmp_path):
    assert launcher.read_saved_port() is None
    launcher.save_port(8769)
    assert launcher.read_saved_port() == 8769
    launcher.port_file().write_text("garbage")
    assert launcher.read_saved_port() is None


def test_main_redirects_output_before_parsing(monkeypatch, tmp_path):
    order = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUTOSITE_DB", str(tmp_path / "x.db"))
    monkeypatch.setattr(launcher, "redirect_output_if_windowless",
                        lambda: order.append("redirect"))
    real = cli.build_parser

    def parser():
        order.append("parse")
        return real()
    monkeypatch.setattr(cli, "build_parser", parser)
    cli.main(["init"])
    assert order[:2] == ["redirect", "parse"]
