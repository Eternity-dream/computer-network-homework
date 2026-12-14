"""本机单窗口控制台。会话独立于浏览器连接运行。"""

import csv
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .comparison import Comparison, trial
from .history import PREVIEWS, history, replay, saved, session_info
from .protocol import Timing
from .tiles import PRESETS

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/inter.woff2": ("inter.woff2", "font/woff2"),
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/review.js": ("review.js", "text/javascript"),
    "/alpine.png": ("alpine.png", "image/png"),
    "/spectrum.png": ("spectrum.png", "image/png"),
}


class Console(ThreadingHTTPServer):
    def __init__(self, net, root, port):
        self.net = net
        self.root = root
        self.lock = threading.Lock()
        self.session = None
        self.thread = None
        self.closing = False
        super().__init__(("127.0.0.1", port), Handler)

    def state(self):
        with self.lock:
            session = self.session
        net = self.net
        info = {
            "group": net.group,
            "port": net.port,
            "interface": net.interface,
            "tcp": net.tcp_port,
        }
        if session is None:
            return {"network": info, "status": "idle"}
        if isinstance(session, Comparison):
            pair = session.result or session.snapshot()
            session = session.current
            data = session.snapshot() | {
                "comparison": pair,
                "ok": pair.get("ok", False),
                "status": pair["status"],
                "reason": pair.get("reason", ""),
            }
        else:
            data = session.snapshot()
        return session_info(session.folder, session.config, data)

    def action(self, action, params):
        with self.lock:
            if self.closing:
                raise RuntimeError("控制台正在退出")
            active = self.thread and self.thread.is_alive()
            if action in ("stop", "exit"):
                self.closing = action == "exit"
                if active:
                    self.session.cancelled.set()
                    self.thread.join()
                return
            if active:
                raise RuntimeError("当前传输尚未结束")
            if action == "reset":
                self.session = None
                return
            if action != "start":
                raise ValueError("未知操作")
            image = params.get("image", "alpine")
            if image not in PRESETS:
                raise ValueError("请选择预置图像")
            timing = Timing(interval=float(params.get("interval", 20)) / 1000)
            self.session = trial(
                self.root,
                self.net,
                timing,
                image=image,
                strategy=params.get("strategy", "baseline"),
                receivers=params.get("receivers"),
                scenario=params.get("scenario", "complement"),
                k=int(params.get("k", 0)),
                seed=int(params.get("seed", 42)),
                rate=float(params.get("rate", 0.15)),
            )
            self.thread = threading.Thread(target=self.session.run)
            self.thread.start()

    def server_close(self):
        with self.lock:
            self.closing = True
            if self.thread and self.thread.is_alive():
                self.session.cancelled.set()
                self.thread.join()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, mime="application/json", status=200):
        if mime == "application/json":
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"
        )
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/state":
            return self.reply(self.server.state())
        if path in ASSETS:
            filename, mime = ASSETS[path]
            return self.reply((WEB / filename).read_bytes(), mime)
        session = self.server.session
        if isinstance(session, Comparison):
            session = session.current
        parts = path.split("/")
        try:
            if path == "/api/experiments":
                with (WEB.parent.parent / "docs/results/groups.csv").open(
                    encoding="utf-8", newline=""
                ) as stream:
                    return self.reply(list(csv.DictReader(stream)))
            if path == "/api/history":
                return self.reply(history(self.server.root))
            if len(parts) == 4 and parts[1:3] == ["api", "history"]:
                return self.reply(replay(self.server.root, parts[-1]))
            if len(parts) == 4 and parts[-1] in PREVIEWS:
                _, source, run, name = parts
                if source == "view" and session and run == session.folder.name:
                    return self.reply((session.folder / name).read_bytes(), "image/png")
                if source == "archive":
                    return self.reply(
                        (saved(self.server.root, run) / name).read_bytes(), "image/png"
                    )
        except (OSError, ValueError, KeyError):
            return self.reply({"error": "运行记录不可用"}, status=404)
        self.reply({"error": "资源不存在"}, status=404)

    def do_POST(self):
        host = self.headers.get("Host")
        if (
            host
            not in (
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            )
            or self.headers.get("Origin", f"http://{host}") != f"http://{host}"
            or self.headers.get_content_type() != "application/json"
        ):
            return self.reply({"error": "仅接受本地控制台的 JSON 请求"}, status=403)
        action = self.path.removeprefix("/api/")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError("请检查请求长度")
            params = json.loads(self.rfile.read(length))
            if not isinstance(params, dict):
                raise TypeError("配置格式错误")
            self.server.action(action, params)
        except (ValueError, TypeError, OverflowError) as exc:
            return self.reply({"error": str(exc)}, status=400)
        except (RuntimeError, OSError) as exc:
            return self.reply({"error": str(exc)}, status=409)
        try:
            self.reply({"ok": True})
        finally:
            if action == "exit":
                self.server.shutdown()


def serve(net, root, port, open_browser):
    with Console(net, root, port) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"XORCast 控制台  {url}  退出请按 Ctrl+C", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever(poll_interval=0.1)
        except KeyboardInterrupt:
            pass
