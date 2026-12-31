"""Desktop runtime. Choose the save before importing any game modules."""
import contextlib
import multiprocessing
import os
from pathlib import Path
import sys
import threading
import traceback

TITLE = "Play to Clinch"


if sys.platform == "win32":
    from desktop_windows import choose_mode, support, show_error
else:
    from desktop_mac import choose_mode, support, show_error


def configure(mode):
    if mode not in ("college", "lab"):
        raise ValueError("Unknown game mode")
    os.environ.pop("JHSAA_LAB_DEV_OVERRIDE", None)
    os.environ.pop("JHSAA_LAB_MODE", None)
    os.environ["GEN_WORKERS"] = "1"
    if mode == "lab":
        os.environ["JHSAA_LAB_MODE"] = "1"
        save = Path.home() / ".tennis-team-manager" / "jhsaa_lab.db"
    else:
        save = support() / "tennis.db"
        save.parent.mkdir(parents=True, exist_ok=True)
    os.environ["TENNIS_DB_PATH"] = str(save)
    from app.dbpath import resolve_db_path
    if Path(resolve_db_path()) != save:
        raise RuntimeError(f"Cannot use {save}. Check folder permissions and free space.")
    return save


def game_app(mode):
    configure(mode)
    from app.web import create_app
    from app import clinch
    # Report templates stay in the bundle. Generated data lives beside the game.
    ingest, render = clinch._sidecar()
    folder = support() / "reports" / mode
    clinch.DATA = ingest.DATA_DIR = render.DATA = folder / "data"
    clinch.SITE = render.SITE = folder / "site"
    clinch.BUILD_INFO = clinch.SITE / ".build.json"
    app = create_app()
    app.config["DESKTOP_GAME"] = mode
    if mode == "lab":
        # Never let a college reset or weekly advance touch the high school save.
        from flask import abort, redirect, request
        @app.before_request
        def high_school_only():
            if request.path.startswith(("/jhsaa", "/clinch/", "/research/export",
                                        "/guide", "/static/", "/api/")):
                return
            if request.method == "GET":
                return redirect("/jhsaa-lab")
            abort(403)
    return app


@contextlib.contextmanager
def serving(mode, port):
    from waitress import create_server, wasyncore
    from werkzeug.wrappers import Response
    app = game_app(mode)
    host = f"127.0.0.1:{port}"
    origin = "http://" + host

    def local(environ, start_response):
        if (environ.get("HTTP_HOST") != host
                or environ.get("HTTP_ORIGIN", origin) != origin
                or environ.get("HTTP_SEC_FETCH_SITE") in ("cross-site", "same-site")
                or (environ["REQUEST_METHOD"] == "POST" and
                    not (environ.get("HTTP_ORIGIN") == origin or
                         environ.get("HTTP_REFERER", "").startswith(origin + "/")))):
            return Response("Local game only", 403)(environ, start_response)
        return app(environ, start_response)

    # One stable origin per mode keeps WebKit preferences across restarts.
    connections = {}
    server = create_server(local, map=connections, host="127.0.0.1", port=port, threads=6)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        # College opens on the title screen (Continue / New game); the first
        # page a player sees should be the game, not a table.
        yield origin + ("/jhsaa-lab" if mode == "lab" else "/title")
    finally:
        server.task_dispatcher.shutdown(cancel_pending=False, timeout=120)
        # Close the sockets on the thread polling them. Closing them from the
        # Cocoa thread can interrupt select() with EBADF on macOS.
        server.trigger.pull_trigger(lambda: wasyncore.close_all(map=connections))
        thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError("The game server did not stop.")


def play():
    import webview
    mode = choose_mode()
    if not mode:
        return
    webview.settings["ALLOW_DOWNLOADS"] = True
    options = {}
    if sys.platform == "win32":
        from webview.platforms import winforms
        if not winforms.is_chromium:
            raise RuntimeError("Install the Microsoft Edge WebView2 Runtime and reopen the game.")
        options["storage_path"] = str(support() / "WebView2")
    with serving(mode, 47851 if mode == "college" else 47852) as url:
        title = TITLE + (" — High School" if mode == "lab" else " — College")
        window = webview.create_window(title, url, width=1220, height=780,
                                       min_size=(800, 540), confirm_close=True)
        def busy():
            if any(t.name == "jhsaa-lab-job" for t in threading.enumerate()):
                return False
        window.events.closing += busy
        webview.start(private_mode=False, **options)


def smoke_test(mode):
    """Exercise a packaged copy in a fresh home. Never open a player's save."""
    import tempfile
    from http.client import HTTPConnection
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        os.environ.update(HOME=home, USERPROFILE=home, LOCALAPPDATA=str(Path(home) / "Local"))
        if sys.platform == "win32":
            assert choose_mode(check=mode) == mode
        os.environ["PTC_NO_BOOT_WARM"] = "1"
        port = 47851 if mode == "college" else 47852
        with serving(mode, port) as url:
            expected = 'Start your league' if mode == 'college' else 'High school tennis'
            with contextlib.closing(HTTPConnection("127.0.0.1", port, timeout=60)) as conn:
                for path, match in [("/start" if mode == "college" else "/jhsaa-lab", expected),
                                    *([("/title", "New game")] if mode == "college" else []),
                                    ("/static/assets/logo-mark.svg", "<svg")]:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    assert response.status == 200 and match.encode() in response.read()
            if sys.platform in ("darwin", "win32"):
                if sys.platform == "darwin" and mode == "college":
                    choose_mode(check=True)
                # The window check reads the New game page's heading and posts
                # from it, so point it there; the game itself opens on /title,
                # which the request loop above fetched.
                check_window(url if mode == "lab" else f"http://127.0.0.1:{port}/start", expected)


def check_window(url, expected):
    """Open the packaged game window and check the actual first screen."""
    import webview
    result = []
    window = webview.create_window(TITLE, url)
    def verify():
        try:
            if window.events.loaded.wait(45):
                result.append(window.evaluate_js("document.querySelector('h1').innerText"))
                if expected == "Start your league":
                    # A POST from the embedded browser must pass the local guard.
                    from queue import Queue
                    posted = Queue()
                    window.evaluate_js("""
                        fetch('/world/mix/delete', {method:'POST',
                          headers:{'Content-Type':'application/json'},
                          body:JSON.stringify({name:'empty-smoke-test'})})
                          .then(r => r.status)
                    """, callback=posted.put)
                    status = posted.get(timeout=15)
                    if status != 200:
                        result.append(status)
        finally:
            window.destroy()
    if sys.platform == "win32":
        from webview.platforms import winforms
        assert winforms.is_chromium, "WebView2 Runtime missing"
    webview.start(verify)
    assert result == [expected], result


def main():
    support().mkdir(parents=True, exist_ok=True)
    with (support() / "launch.log").open("w", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        try:
            play()
        except Exception as exc:
            traceback.print_exc()
            show_error(f"{exc}\n\nSee {log.name}")
            raise SystemExit(1)


def launch():
    multiprocessing.freeze_support()
    if sys.argv[1:2] == ["--smoke-test"]:
        errors = []
        threading.excepthook = lambda details: errors.append(details.exc_value)
        try:
            smoke_test(sys.argv[2])
        except Exception:
            if sys.platform == "win32":
                Path("smoke-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
                raise SystemExit(1)
            raise
        assert not errors, errors
    else:
        main()
