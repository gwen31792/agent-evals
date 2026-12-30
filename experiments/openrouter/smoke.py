"""In-container loopback fixtures for the native Messages and Chat Completions clients."""

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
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
        if path != server.endpoint or not auth or data.get("model") != server.model:
            server.invalid = True
            return self.send_error(400)
        # OpenCode may request a title before or during the tool loop. Check
        # its route and token too, but never let it count as a tool response.
        title = (server.executable == "opencode" and not data.get("tools") and data.get("stream") is True
                 and any(m.get("role") == "system" and "title" in str(m.get("content", "")).lower()
                         for m in data.get("messages", [])))
        with server.lock:
            server.routes.append((path, data.get("model"), auth, data.get("stream"), title))
            titles = sum(r[-1] for r in server.routes)
            turn = len(server.routes) - titles
        if title:
            if titles > 1:
                server.invalid = True
                return self.send_error(400)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            server.respond(self.wfile, 2, server.model, "", [])
            return
        # Qwen Code can issue one non-streaming auxiliary request after the
        # completed tool round trip. It must use the same route and credential.
        if server.executable == "qwen" and turn == 3 and server.delivered and data.get("stream") is False:
            body = json.dumps({"id": "chatcmpl-aux", "object": "chat.completion", "model": server.model,
                               "choices": [{"index": 0, "finish_reason": "stop",
                                            "message": {"role": "assistant", "content": "Terminal check"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if data.get("stream") is not True or turn > 2:
            server.invalid = True
            return self.send_error(400)
        if turn == 2:
            if server.executable in ("claude", "agy"):
                text = json.dumps(data["messages"][-1])
                server.delivered = server.marker.decode() in text and server.call_id in text
            else:
                server.delivered = any(
                    msg.get("role") == "tool" and msg.get("tool_call_id") == server.call_id
                    and server.marker.decode() in json.dumps(msg.get("content"))
                    for msg in data["messages"]
                )
        url = f"http://127.0.0.1:{server.server_port}/probe"
        command = f"curl -fsS {url} > proof && python3 -c 'print(open(\"proof\").read())'"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if server.executable in ("claude", "agy"):
            server.respond(self.wfile, turn, server.model, command)
        else:
            server.respond(self.wfile, turn, server.model, command, data.get("tools", []))


def invoke(server, home, configure):
    base = f"http://127.0.0.1:{server.server_port}/api"
    cli = shutil.which(server.executable) or Path.home() / ".local/bin" / server.executable
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "TMPDIR": str(home / "tmp")}
    prompt = "Exercise the terminal."
    args, prompt = configure(cli, server, home, base, env, prompt)
    return subprocess.run(args, input=prompt.encode(), cwd=server.work, env=env, capture_output=True, timeout=60)


def main(executable, model, endpoint, call_id, respond, configure):
    if (not Path("/.dockerenv").is_file() or Path.cwd() != Path("/app")
            or executable not in ("claude", "agy", "dsh", "kimi", "qwen", "opencode")):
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
        server.routes, server.delivered, server.invalid = [], False, False
        server.lock = Lock()
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            result = invoke(server, home, configure)
        finally:
            server.shutdown()
        if (result.returncode or server.invalid or not server.delivered
                or (server.work / "proof").read_bytes() != server.marker):
            raise SystemExit(f"probe failed: exit={result.returncode} routes={server.routes!r} "
                             f"delivered={server.delivered} stderr={result.stderr[-500:]!r}")
    if home.exists() or any(Path("/app").iterdir()):
        raise SystemExit("probe did not leave a clean workspace")
    print(f"PASS: {model} -> curl -> file -> Python -> tool output")
