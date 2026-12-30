"""In-container loopback fixtures for the native Messages and Chat Completions clients."""

import json
import os
import secrets
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/probe":
            body = self.server.marker
        elif self.path == "/api/v1/models":
            body = json.dumps({"object": "list", "data": [{"id": self.server.model, "object": "model"}]}).encode()
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "application/json" if self.path.endswith("models") else "text/plain")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        server = self.server
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        path = urlsplit(self.path).path
        auth = self.headers.get("Authorization") == f"Bearer {server.token}"
        server.routes.append((path, data.get("model"), auth, data.get("stream")))
        if path != server.endpoint or not auth or data.get("model") != server.model or not data.get("stream"):
            return self.send_error(400)
        turn = len(server.routes)
        if turn == 2:
            text = json.dumps(data["messages"][-1])
            server.delivered = server.marker.decode() in text and server.call_id in text
        elif turn != 1:
            return self.send_error(400)
        url = f"http://127.0.0.1:{server.server_port}/probe"
        command = f"curl -fsS {url} > proof && python3 -c 'print(open(\"proof\").read())'"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        server.respond(self.wfile, turn, server.model, command)


def invoke(server, home, configure):
    base = f"http://127.0.0.1:{server.server_port}/api"
    cli = Path.home() / ".local/bin" / server.executable
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "TMPDIR": str(home / "tmp")}
    prompt = "Exercise the terminal."
    args, prompt = configure(cli, server, home, base, env, prompt)
    return subprocess.run(args, input=prompt.encode(), cwd=server.work, env=env, capture_output=True, timeout=60)


def main(executable, model, endpoint, call_id, respond, configure):
    if not Path("/.dockerenv").is_file() or Path.cwd() != Path("/app") or executable not in ("claude", "agy"):
        raise SystemExit("use experiments.run --smoke")
    socket.getaddrinfo("openrouter.ai", 443)
    for host in ("registry.npmjs.org", "api.openai.com"):
        try:
            socket.getaddrinfo(host, 443)
        except socket.gaierror:
            continue
        raise SystemExit(f"unexpected DNS access to {host}")
    with socket.create_connection(("127.0.0.1", 8080), timeout=5):
        pass
    with TemporaryDirectory(dir=Path.home()) as temp, ThreadingHTTPServer(("127.0.0.1", 0), Stub) as server:
        home = Path(temp)
        (home / "tmp").mkdir()
        server.work = home / "work"
        server.work.mkdir()
        server.executable, server.model = executable, model
        server.endpoint, server.call_id, server.respond = endpoint, call_id, respond
        server.token, server.marker = secrets.token_hex(16), secrets.token_hex(12).encode()
        server.routes, server.delivered = [], False
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            result = invoke(server, home, configure)
        finally:
            server.shutdown()
        if (result.returncode or len(server.routes) != 2 or not server.delivered
                or (server.work / "proof").read_bytes() != server.marker):
            raise SystemExit(f"probe failed: exit={result.returncode} routes={server.routes!r} "
                             f"delivered={server.delivered}")
    if home.exists() or any(Path("/app").iterdir()):
        raise SystemExit("probe did not leave a clean workspace")
    print(f"PASS: {model} -> curl -> file -> Python -> tool output")
