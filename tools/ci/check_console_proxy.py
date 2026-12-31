"""Run the console's Nginx configuration against a synthetic gateway."""

import http.client
import re
import shutil
import subprocess
import tempfile
import threading
import time
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "apps/console/dist"
received: list[tuple[str, Message]] = []
release_stream = threading.Event()


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *_: object) -> None:
        pass

    def do_GET(self) -> None:
        received.append((self.path, self.headers))
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Set-Cookie", "synthetic=1; Path=/")
        self.end_headers()
        self.wfile.write(b"first\n")
        self.wfile.flush()
        if self.path.endswith("/stream"):
            release_stream.wait(10)


def config(folder: Path, upstream: int, port: int) -> Path:
    text = (ROOT / "apps/console/nginx.conf").read_text()
    for old, new in (
        ("gateway:3082", f"127.0.0.1:{upstream}"),
        ("listen 3091", f"listen 127.0.0.1:{port}"),
        ("/usr/share/nginx/console", str(DIST)),
        (" /tmp/", f" {folder}/"),
        ("/dev/stdout", f"{folder}/access.log"),
    ):
        assert old in text, old
        text = text.replace(old, new)
    path = folder / "nginx.conf"
    path.write_text(text)
    return path


def free_port() -> int:
    with ThreadingHTTPServer(("127.0.0.1", 0), Gateway) as server:
        return int(server.server_address[1])


def check(port: int, log: Path) -> None:
    def get(
        path: str, headers: dict[str, str] | None = None
    ) -> tuple[int, http.client.HTTPMessage, bytes]:
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        client.request("GET", path, headers=headers or {})
        response = client.getresponse()
        return response.status, response.headers, response.read()

    status, headers, page = get("/")
    assert status == 200 and b'id="root"' in page
    assert headers["Cache-Control"] == "no-cache"
    policy = headers["Content-Security-Policy"]
    assert "script-src 'self';" in policy and "frame-ancestors 'none'" in policy
    script = next((DIST / "assets").glob("index-*.js")).name
    status, headers, _ = get(f"/assets/{script}")
    assert status == 200 and "immutable" in headers["Cache-Control"]
    assert headers["Content-Security-Policy"] and headers["X-Content-Type-Options"]
    # A small font subset inlined by the bundler is blocked by this CSP.
    assert "font-src 'self';" in policy
    styles = b"".join(
        get("/assets/" + f.name)[2] for f in (DIST / "assets").glob("*.css")
    )
    assert b"data:font/" not in styles
    fonts = set(re.findall(rb"/assets/[\w.-]+\.woff2", styles))
    for family in (b"figtree", b"jetbrains-mono"):
        assert any(font.startswith(b"/assets/" + family + b"-") for font in fonts)
    for font in fonts:
        status, headers, body = get(font.decode("ascii"))
        assert status == 200 and body.startswith(b"wOF2")
        assert "immutable" in headers["Cache-Control"]
    assert get("/healthz")[0] == 204
    for path in ("/status", "/status/"):
        code, status_headers, content = get(path)
        assert code == 200 and content == page
        assert status_headers["Cache-Control"] == "no-cache"
        assert status_headers["Content-Security-Policy"] == policy
    assert get("/api/v1/admin/tenants")[0] == 404
    assert get("/status/private")[0] == 404

    # Only the console listener's own paths leave the proxy.
    for path in ("/missing", "/health", "/metrics", "/v1/chat", "/v1/adminx", "/v1/"):
        assert get(path)[0] == 404, path
    assert not received
    assert get("/v1/console/status")[0] == 200
    assert received.pop()[0] == "/v1/console/status"

    status, headers, _ = get(
        "/v1/console/session",
        {
            "Authorization": "Bearer synthetic-platform-key",
            "Cookie": "synthetic=1",
            "Origin": "https://console.example.test",
            "X-CSRF-Token": "synthetic-csrf",
            "X-Forwarded-For": "192.0.2.1, 100.64.0.7",
            "X-Real-IP": "192.0.2.2",
        },
    )
    assert status == 200 and headers.get_all("Cache-Control") == ["no-store"]
    assert headers["Set-Cookie"] == "synthetic=1; Path=/"
    path, sent = received.pop()
    assert path == "/v1/console/session" and "Authorization" not in sent
    assert sent["Cookie"] == "synthetic=1" and sent["X-CSRF-Token"] == "synthetic-csrf"
    assert sent["Origin"] == "https://console.example.test"
    assert sent.get_all("X-Real-IP") == ["100.64.0.7"]
    assert sent.get_all("X-Forwarded-For") == ["100.64.0.7"]
    assert get("/ready", {"X-Real-IP": "192.0.2.2"})[0] == 200
    assert received.pop()[1].get_all("X-Real-IP") == ["127.0.0.1"]

    client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    client.request("GET", "/v1/admin/logs/gateway/stream?token=synthetic")
    assert client.getresponse().readline() == b"first\n"
    release_stream.set()
    client.close()
    assert "synthetic" not in log.read_text() and "/v1/" not in log.read_text()


def main() -> None:
    nginx = shutil.which("nginx")
    assert nginx and DIST.is_dir(), "Install Nginx and build the console first"
    server = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as temp:
        folder, port = Path(temp), free_port()
        path = config(folder, server.server_address[1], port)
        process = subprocess.Popen([nginx, "-c", path, "-g", "daemon off;"])
        try:
            for _ in range(50):
                try:
                    http.client.HTTPConnection("127.0.0.1", port).connect()
                    break
                except OSError:
                    time.sleep(0.1)
            check(port, folder / "access.log")
        finally:
            process.terminate()
            process.wait(10)
    print("console proxy: assets, headers, routes, client address and streams OK")


if __name__ == "__main__":
    main()
