import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote


class _DaemonHTTPServer(ThreadingHTTPServer):
    daemon_threads = True


class AssetServer:
    def __init__(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def set_root(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir).resolve()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                rel = unquote(self.path.split("?", 1)[0]).lstrip("/")
                if not rel:
                    self.send_error(404)
                    return
                try:
                    target = (server_ref.root_dir / rel).resolve()
                    if not target.is_relative_to(server_ref.root_dir) or not target.is_file():
                        self.send_error(404)
                        return
                    mime, _ = mimetypes.guess_type(target.name)
                    data = target.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mime or "application/octet-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(data)
                except Exception:
                    self.send_error(500)

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = _DaemonHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_port
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None