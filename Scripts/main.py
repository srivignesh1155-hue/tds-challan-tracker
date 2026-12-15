"""IT Compliance Suite: one local web server, every Income Tax tool in tabs.

RUN:  double-click "IT Suite.vbs" (no console window), or:  python Scripts/main.py
"""
import json
import os
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.dont_write_bytecode = True
SUITE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SUITE_DIR)

from store import DATA_DIR

# pythonw has no console, so anything printed goes to a log file
if sys.stdout is None or sys.stderr is None:
    os.makedirs(DATA_DIR, exist_ok=True)
    sys.stdout = sys.stderr = open(os.path.join(DATA_DIR, "app.log"), "a", encoding="utf-8", buffering=1)

import config
import payments
import portal
import tds_clients

PORT = int(os.environ.get("IT_SUITE_PORT", 8780))
URL = f"http://127.0.0.1:{PORT}/"
WEB_DIR = os.path.join(SUITE_DIR, "web")
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}
LOCAL_NAMES = ("127.0.0.1", "localhost")
PAGES = {"/": "home.html", "/clients/tds": "tds.html", "/settings": "settings.html",
         "/tds-challans": "payments.html"}
ASSETS = ("/suite.css", "/nav.css", "/nav.js", "/common.js")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---- tool screens -------------------------------------------------------------
def data_files():
    """(label, file) of everything the suite stores."""
    rows = [("tds_clients", "Client master: TDS deductors (TAN) and their logins", "tds_clients.json"),
            ("tds_challans", "TDS challans", "tds_challans.json"),
            ("settings", "Folder settings", "settings.json")]
    out = []
    for key, label, name in rows:
        path = os.path.join(DATA_DIR, name)
        saved = os.path.getmtime(path) if os.path.exists(path) else None
        out.append({"key": key, "label": label, "path": path,
                    "saved": f"{datetime.fromtimestamp(saved):%d-%b-%Y %H:%M}" if saved else ""})
    return out


def open_data_folder(_):
    os.makedirs(DATA_DIR, exist_ok=True)
    os.startfile(DATA_DIR)


# ---- home, clients, settings --------------------------------------------------
def home(_):
    everyone = tds_clients.logins().values()
    active = [c for c in everyone if c.get("active", True)]
    tools = [{"url": "/tds-challans", "num": "01", "title": "TDS Challans",
              "blurb": "TDS challans for each TAN, by quarter, using the Income Tax TDS login from the Client master.",
              "running": payments.TDS.job["running"]}]
    return {"tools": tools, "stats": {
        "Active deductors": len(active),
        "Inactive": len(everyone) - len(active),
        "Password OK": sum(c["status"] == portal.STATUS_OK for c in active),
        "Wrong password": sum(c["status"] == portal.STATUS_WRONG for c in active),
        "2FA / Aadhaar": sum(c["status"] == portal.STATUS_2FA for c in active),
    }}


def secrets(body):
    """Saved passwords, for Show / Copy on the Client Master. POST only, so another website cannot ask."""
    saved = {tan: {"traces": r["traces_password"], "it": r["it_password"]} for tan, r in tds_clients.load().items()}
    if body.get("key"):
        return {"value": saved[body["key"]][body["field"]]}
    return {"all": saved}


BROWSE_SCRIPT = """
import sys, tkinter as tk
from tkinter import filedialog
root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
if sys.argv[1] == "file":
    path = filedialog.askopenfilename(parent=root, filetypes=[("Excel files", "*.xlsx")])
else:
    path = filedialog.askdirectory(parent=root)
sys.stdout.write(path or "")
"""


def browse(body):
    """Windows file / folder picker (its own process, tkinter needs a main thread)."""
    kind = "file" if body.get("kind") == "file" else "folder"
    out = subprocess.run([sys.executable, "-c", BROWSE_SCRIPT, kind], capture_output=True, encoding="utf-8",
                         creationflags=NO_WINDOW, env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout.strip()
    return {"path": os.path.normpath(out) if out else ""}


def open_folder(body):
    key = body.get("key")
    if key not in config.FOLDERS:
        raise ValueError("Unknown folder")
    os.startfile(config.folder(key))


GETS = {
    **payments.GETS,
    **tds_clients.GETS,
    "/api/home": home,
    "/api/settings": lambda _: {"folders": config.overview(), "files": data_files()},
}
POSTS = {
    **payments.POSTS,
    **tds_clients.POSTS,
    "/api/Data/open": open_data_folder,
    "/api/secrets": secrets,
    "/api/settings/set": lambda b: config.set_path(b.get("key"), b.get("path")),
    "/api/open-folder": open_folder,
    "/api/browse": browse,
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, body, kind="application/json", filename=None):
        self.send_response(code)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def json(self, data, code=200):
        self.send(code, json.dumps(data).encode())

    def local(self):
        """False for requests another website made the browser send."""
        if (self.headers.get("Host") or "").split(":")[0] not in LOCAL_NAMES:
            return False
        origin = self.headers.get("Origin")
        return not origin or urlsplit(origin).netloc == self.headers.get("Host")

    def run_route(self, route, data):
        try:
            result = route(data)
        except PermissionError as e:
            return self.json({"error": f"File is locked, close it and retry: {e.filename}"}, 400)
        except Exception as e:
            return self.json({"error": str(e)}, 400)
        self.json({"ok": True} if result is None else result)

    def do_GET(self):
        if not self.local():
            return self.json({"error": "forbidden"}, 403)
        url = urlsplit(self.path)
        downloads = tds_clients.FILES
        if url.path in downloads:
            filename, build = downloads[url.path]
            return self.send(200, build(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename)
        name = PAGES.get(url.path) or (url.path[1:] if url.path in ASSETS else None)
        if name:
            with open(os.path.join(WEB_DIR, name), "rb") as f:
                return self.send(200, f.read(), TYPES[os.path.splitext(name)[1]])
        if url.path in GETS:
            return self.run_route(GETS[url.path], {k: v[0] for k, v in parse_qs(url.query).items()})
        self.json({"error": "not found"}, 404)

    def do_POST(self):
        if not self.local():
            return self.json({"error": "forbidden"}, 403)
        path = urlsplit(self.path).path
        if path == "/api/quit":
            self.json({"ok": True})
            return threading.Thread(target=self.server.shutdown).start()
        if path not in POSTS:
            return self.json({"error": "not found"}, 404)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.json({"error": "invalid request"}, 400)
        self.run_route(POSTS[path], body)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # a second start fails instead of sharing the port


def main():
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        webbrowser.open(URL)  # already running
        return
    print(f"IT Compliance Suite running at {URL}")
    if not os.environ.get("IT_SUITE_NO_BROWSER"):
        threading.Timer(0.5, lambda: webbrowser.open(URL)).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
