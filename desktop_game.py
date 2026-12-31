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
    from desktop_windows import support, show_error
else:
    from desktop_mac import support, show_error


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


PICKER_PORT = 47850
_PICKER_CSS = """
html,body{height:100%;margin:0}
body{background:#0e1512 center/cover no-repeat fixed;color:#fff;font-family:var(--font-text,'Helvetica Neue',Arial,sans-serif)}
.wrap{display:flex;flex-direction:column;box-sizing:border-box;min-height:100vh;width:min(600px,100%);
  padding:48px 44px 36px 56px;background:rgba(9,14,12,.80);-webkit-backdrop-filter:blur(16px) saturate(1.1);
  backdrop-filter:blur(16px) saturate(1.1);border-right:1px solid rgba(255,255,255,.14)}
.brand{display:flex;align-items:center;gap:18px}
.brand img{width:84px;height:84px;display:block;flex:none}
h1{font:800 88px/.9 var(--font-wordmark,'Arial Narrow',sans-serif);letter-spacing:.01em;margin:0;white-space:nowrap}
.tag{font-size:17px;line-height:22px;color:rgba(255,255,255,.82);margin-top:8px;letter-spacing:.14em;text-transform:uppercase}
.menu{display:flex;flex-direction:column;gap:6px;margin:auto 0}
.item{display:block;padding:14px 18px;border-left:4px solid transparent;border-radius:0 8px 8px 0;color:#fff;text-decoration:none}
.item b{display:block;font:800 58px/58px var(--font-wordmark,'Arial Narrow',sans-serif);letter-spacing:.01em}
.item span{display:block;font-size:16px;line-height:23px;color:rgba(255,255,255,.82)}
.item:hover,.item:focus-visible{background:rgba(255,255,255,.12);outline:0}
.item.first{border-left-color:#f28a2e}
.note{font-size:14px;line-height:20px;color:rgba(255,255,255,.72);margin:0}
.wait{font:800 58px/60px var(--font-wordmark,'Arial Narrow',sans-serif);margin:auto 0 8px}
"""


def _picker_page(photo, body):
    art = f" style=\"background-image:url('/static/photos/{photo}')\"" if photo else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{TITLE}</title>
<link rel="stylesheet" href="/static/css/tokens/fonts.css"><style>{_PICKER_CSS}</style></head>
<body{art}><main class="wrap">
<div class="brand"><img src="/static/assets/logo-mark-white.svg" alt="">
<div><h1>{TITLE}</h1><div class="tag">Tennis Manager</div></div></div>
{body}</main></body></html>""".encode("utf-8")


_PICKER_MENU = """<nav class="menu" aria-label="Choose a game">
<a class="item first" href="/pick/college"><b>College tennis</b><span>Coach a team, recruit players or follow a league</span></a>
<a class="item" href="/pick/lab"><b>High school tennis</b><span>Simulate seasons in Jefferson and follow players over time</span></a>
</nav><p class="note">Each game saves separately on this computer.</p>"""


@contextlib.contextmanager
def picker(port=PICKER_PORT):
    """The first screen: the game's picture, its name, and the two games.

    The choice has to be made BEFORE any game module is imported (the save
    file and the mode are process-wide), so this is a tiny server of its own
    that reads only static files. It used to be a native dialog box in front
    of the window; the owner opened the game and got a system prompt where a
    title screen belonged. Yields (url, state); state.chosen is set and
    state.mode holds "college" or "lab" once a game is picked."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import mimetypes
    import random
    import types
    # Resolve the folder itself: in a Mac .app the bundled data is a symlink
    # (Frameworks → Resources), and a file's resolved path is only "inside"
    # a resolved folder. Unresolved, every static file answered 404 on Mac.
    static = (Path(__file__).resolve().parent / "app" / "web" / "static").resolve()
    photos = sorted(p.name for p in (static / "photos").glob("*")
                    if p.suffix.lower() in (".webp", ".jpg", ".jpeg", ".png")) if (static / "photos").is_dir() else []
    photo = random.choice(photos) if photos else None
    state = types.SimpleNamespace(mode=None, chosen=threading.Event())
    host = f"127.0.0.1:{port}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, kind="text/html; charset=utf-8", status=200):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store" if kind.startswith("text/html") else "max-age=3600")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.reply(b"Local game only", status=403)
            path = self.path.split("?", 1)[0]
            if path == "/":
                return self.reply(_picker_page(photo, _PICKER_MENU))
            if path in ("/pick/college", "/pick/lab"):
                state.mode = path.rsplit("/", 1)[1]
                state.chosen.set()
                name = "high school tennis" if state.mode == "lab" else "college tennis"
                return self.reply(_picker_page(photo, f'<p class="wait">Opening {name}…</p>'
                                               '<p class="note">This takes a few seconds.</p>'))
            if path.startswith("/static/"):
                target = (static / path[len("/static/"):]).resolve()
                if target.is_relative_to(static) and target.is_file():
                    kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    return self.reply(target.read_bytes(), kind)
            self.reply(b"Not found", status=404)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, name="picker", daemon=True)
    thread.start()
    try:
        yield "http://" + host + "/", state
    finally:
        server.shutdown()
        server.server_close()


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
    """One window from the first moment: the chooser, then the chosen game.

    The game's server cannot start until a game is picked (see `picker`), so
    the window opens on the chooser and a worker thread starts the game and
    points the window at it."""
    import webview
    webview.settings["ALLOW_DOWNLOADS"] = True
    options = {}
    if sys.platform == "win32":
        from webview.platforms import winforms
        if not winforms.is_chromium:
            raise RuntimeError("Install the Microsoft Edge WebView2 Runtime and reopen the game.")
        options["storage_path"] = str(support() / "WebView2")
    with picker() as (start_url, pick):
        window = webview.create_window(TITLE, start_url, width=1220, height=780,
                                       min_size=(800, 540), confirm_close=True)
        closed = threading.Event()
        window.events.closed += closed.set

        def busy():
            if any(t.name == "jhsaa-lab-job" for t in threading.enumerate()):
                return False
        window.events.closing += busy
        failure = []

        def run():
            try:
                while not pick.chosen.wait(0.2):
                    if closed.is_set():
                        return
                mode = pick.mode
                with serving(mode, 47851 if mode == "college" else 47852) as url:
                    try:
                        window.set_title(TITLE + (" — High School" if mode == "lab" else " — College"))
                    except Exception:
                        pass                      # a title is not worth failing the launch
                    window.load_url(url)
                    closed.wait()
            except Exception as exc:
                traceback.print_exc()
                failure.append(exc)
                try:
                    window.destroy()
                except Exception:
                    pass

        worker = threading.Thread(target=run, name="game", daemon=True)
        webview.start(worker.start, private_mode=False, **options)
        closed.set()
        worker.join(timeout=130)
        if failure:
            raise failure[0]


def smoke_test(mode):
    """Exercise a packaged copy in a fresh home. Never open a player's save."""
    import tempfile
    from http.client import HTTPConnection
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        os.environ.update(HOME=home, USERPROFILE=home, LOCALAPPDATA=str(Path(home) / "Local"))
        os.environ["PTC_NO_BOOT_WARM"] = "1"
        # The chooser is the first thing a player sees and reads the bundled
        # static files directly, so prove it from the packaged copy.
        with picker() as (_, pick):
            with contextlib.closing(HTTPConnection("127.0.0.1", PICKER_PORT, timeout=30)) as conn:
                for path, match in [("/", "High school tennis"), ("/static/css/tokens/fonts.css", "font-face"),
                                    ("/static/assets/logo-mark-white.svg", "<svg"), (f"/pick/{mode}", "Opening")]:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    assert response.status == 200 and match.encode() in response.read(), path
            assert pick.mode == mode
        port = 47851 if mode == "college" else 47852
        with serving(mode, port) as url:
            expected = 'Start your league' if mode == 'college' else 'High school tennis'
            with contextlib.closing(HTTPConnection("127.0.0.1", port, timeout=60)) as conn:
                for path, match in [("/start" if mode == "college" else "/jhsaa-lab", expected),
                                    *([("/title", "New game"),
                                       # A built copy must know its own version (0.0.0 shipped once).
                                       ("/credits", "<b>Version</b>20"),
                                       ("/credits", "Ron Bronson")] if mode == "college" else []),
                                    ("/static/assets/logo-mark.svg", "<svg")]:
                    conn.request("GET", path)
                    response = conn.getresponse()
                    assert response.status == 200 and match.encode() in response.read()
            if sys.platform in ("darwin", "win32"):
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
