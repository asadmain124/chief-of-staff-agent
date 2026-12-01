"""The desktop launcher: one copy per folder, a free port when the usual one is taken, tools found from Finder."""
import json
import os
import socket
import urllib.request

from chief_of_staff import cli, desktop


def _home(tmp_path):
    home = tmp_path / "home"
    return home, str(home / "roles"), str(home / "data"), str(home / "cos.yaml")


def _get(url, cookie=None):
    req = urllib.request.Request(url, headers={"Cookie": cookie} if cookie else {})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.read().decode()


def test_start_serves_pages_and_records_instance(tmp_path):
    home, roles, data, settings = _home(tmp_path)
    running = desktop.start(home, roles, data, settings, port=0)
    try:
        info = json.loads((home / desktop.INSTANCE_FILE).read_text())
        assert info["port"] == running.port and info["token"] in running.url
        if os.name != "nt":
            assert (home / desktop.INSTANCE_FILE).stat().st_mode & 0o077 == 0
        assert desktop.running_instance(home) == running.url
        status, page = _get(f"http://127.0.0.1:{running.port}/setup", f"cos={info['token']}")
        assert status == 200 and "Your AI model" in page
    finally:
        running.stop()
    assert not (home / desktop.INSTANCE_FILE).exists()
    assert desktop.running_instance(home) is None


def test_stale_or_foreign_instance_file_is_ignored(tmp_path):
    home, *_ = _home(tmp_path)
    home.mkdir()
    (home / desktop.INSTANCE_FILE).write_text(json.dumps({"port": 1, "token": "x"}))
    assert desktop.running_instance(home) is None
    (home / desktop.INSTANCE_FILE).write_text("not json")
    assert desktop.running_instance(home) is None


def test_wrong_token_is_not_treated_as_running(tmp_path):
    home, roles, data, settings = _home(tmp_path)
    running = desktop.start(home, roles, data, settings, port=0)
    try:
        (home / desktop.INSTANCE_FILE).write_text(json.dumps({"port": running.port, "token": "wrong"}))
        assert desktop.running_instance(home) is None
    finally:
        running.stop()


def test_busy_port_falls_back_to_a_free_one(tmp_path):
    home, roles, data, settings = _home(tmp_path)
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        taken = busy.getsockname()[1]
        running = desktop.start(home, roles, data, settings, port=taken)
        try:
            assert running.port != taken
        finally:
            running.stop()


def test_second_launch_opens_the_running_copy(tmp_path, monkeypatch, capsys):
    home, roles, data, settings = _home(tmp_path)
    opened = []
    monkeypatch.setattr(desktop.webbrowser, "open", opened.append)
    running = desktop.start(home, roles, data, settings, port=0)
    try:
        assert desktop.launch(home, roles, data, settings, port=0) == 0
        assert opened == [running.url]
        assert "already running" in capsys.readouterr().out
    finally:
        running.stop()


def test_tool_folders_are_appended_to_path(tmp_path, monkeypatch):
    tools = tmp_path / ".local" / "bin"
    tools.mkdir(parents=True)
    monkeypatch.setattr(desktop.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin")
    desktop.prepare_environment()
    parts = os.environ["PATH"].split(os.pathsep)
    assert parts[0] == "/usr/bin" and str(tools) in parts
    desktop.prepare_environment()
    assert os.environ["PATH"].split(os.pathsep).count(str(tools)) == 1


def test_catalog_works_outside_a_checkout(tmp_path, capsys):
    home = tmp_path / "home"
    (home / "roles").mkdir(parents=True)
    assert cli.main(["--home", str(home), "apps", "catalog"]) == 0
    out = capsys.readouterr().out
    assert "hosted" in out and len(out.splitlines()) > 3


def test_reload_never_leaves_requests_without_a_pipeline(tmp_path, monkeypatch):
    """A setup change rebuilds the pipeline while other requests are being served; they must keep the old one."""
    import shutil
    from pathlib import Path

    from chief_of_staff import app as app_module
    root = Path(__file__).resolve().parent.parent
    home = tmp_path / "home"
    shutil.copytree(root / "roles", home / "roles")
    shutil.copytree(root / "signatures", home / "signatures")
    state = app_module.AppState(home / "roles", home / "data", home / "cos.yaml")
    seen = []
    real = app_module.Pipeline

    def watching(*a, **k):
        seen.append(state.pipe)          # what a concurrent request would see right now
        return real(*a, **k)
    monkeypatch.setattr(app_module, "Pipeline", watching)
    old = state.pipe
    state.reload()
    assert seen == [old] and state.pipe is not old and state.pipe is not None
