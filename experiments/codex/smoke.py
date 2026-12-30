"""Run the installed CLI in a disposable directory against a loopback stub."""

import json
import os
import secrets
import socket
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/probe":
            return self.send_error(404)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.server.marker)

    def do_POST(self):
        if self.path != "/v1/responses":
            return self.send_error(404)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.turns += 1
        turn = self.server.turns
        if turn == 1:
            url = f"http://127.0.0.1:{self.server.server_port}/probe"
            command = f"curl -fsS {url} > proof && python3 -c 'print(open(\"proof\").read())'"
            item = {
                "type": "custom_tool_call", "name": "exec", "call_id": "call_probe",
                "id": "ctc_probe", "status": "completed",
                "input": "text(await tools.exec_command(" + json.dumps({"cmd": command}) + "))",
            }
        elif turn == 2:
            self.server.delivered = self.server.marker in body and b"call_probe" in body
            item = {"type": "message", "id": "msg_probe", "role": "assistant",
                    "status": "completed", "content": [{"type": "output_text", "text": "done"}]}
        else:
            return self.send_error(400)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        response = {"id": f"resp_{turn}", "object": "response"}
        for event in [
            {"type": "response.created", "response": response | {"status": "in_progress"}},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": response | {"status": "completed"}},
        ]:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


def check_network():
    # Resolve the allowlisted host without sending any API requests.
    socket.getaddrinfo("api.openai.com", 443)
    try:
        socket.getaddrinfo("registry.npmjs.org", 443)
    except socket.gaierror:
        pass
    else:
        raise SystemExit("npm registry still resolves during answer phase")
    # The task health check already verified the snapshot. Do not add another
    # HTTP request to the measured archive log before the agent starts.
    with socket.create_connection(("127.0.0.1", 8080), timeout=5):
        pass


def main():
    if not Path("/.dockerenv").is_file() or Path.cwd() != Path("/app"):
        raise SystemExit("use python -m experiments.codex.run --smoke")
    check_network()
    with TemporaryDirectory(dir=Path.home()) as home, ThreadingHTTPServer(("127.0.0.1", 0), Stub) as server:
        work = Path(home, "work")
        work.mkdir()
        scratch = Path(home, "tmp")
        scratch.mkdir()
        server.marker = secrets.token_hex(12).encode()
        server.turns = 0
        server.delivered = False
        Path(home, "config.toml").write_text(f"""
model_provider = "probe"
web_search = "disabled"
check_for_update_on_startup = false
[model_providers.probe]
name = "Local fixture"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
""")
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            process = subprocess.run(
                ["codex", "exec", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox",
                 "--json", "--enable", "unified_exec", "--disable", "enable_request_compression",
                 "--model", "gpt-6.3-astra", "Exercise the terminal."],
                cwd=work,
                env={"HOME": home, "CODEX_HOME": home, "TMPDIR": str(scratch), "PATH": os.environ["PATH"]},
                capture_output=True, timeout=40,
            )
        finally:
            server.shutdown()
        if (process.returncode or server.turns != 2 or not server.delivered
                or (work / "proof").read_bytes() != server.marker):
            raise SystemExit(f"local Codex probe failed after {server.turns} requests")
    if Path(home).exists() or any(Path("/app").iterdir()):
        raise SystemExit("probe did not leave a clean workspace")
    print("PASS: offline Codex exec -> curl -> file -> Python -> tool output")


if __name__ == "__main__":
    main()
