"""Forward authenticated knowledge requests from an HTTPS tunnel to local Ollama."""

import argparse
import hmac
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


MODELS = {"/api/embed": "bge-m3", "/api/chat": "qwen2.5:3b"}
MAX_BODY = 512 * 1024


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        supplied = self.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(supplied, self.server.authorization):
            self.send_error(401)
            return
        if self.path not in MODELS:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                self.send_error(413)
                return
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict) or payload.get("model") != MODELS[self.path]:
                self.send_error(400)
                return
        except (ValueError, OSError):
            self.send_error(400)
            return
        stream = self.path == "/api/chat" and payload.get("stream") is True
        if self.path == "/api/chat":
            options = payload.get("options")
            limit = options.get("num_predict") if isinstance(options, dict) else None
            if type(limit) is not int or not 1 <= limit <= 256:
                limit = 256
            payload = {"model": MODELS[self.path], "messages": payload.get("messages"),
                       "stream": stream, "options": {"num_predict": limit}}
        else:
            payload = {"model": MODELS[self.path], "input": payload.get("input")}
        request = Request("http://127.0.0.1:11434" + self.path,
                          data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        response_started = False
        try:
            with urlopen(request, timeout=55) as upstream:
                if stream:
                    first_line = upstream.readline()
                    if not first_line:
                        self.send_error(502)
                        return
                    self.close_connection = True
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.send_header("Connection", "close")
                    response_started = True
                    self.end_headers()
                    self.wfile.write(first_line)
                    for line in upstream:
                        self.wfile.write(line)
                    return
                body = upstream.read()
        except HTTPError as error:
            self.send_error(400 if 400 <= error.code < 500 else 502)
            return
        except OSError:
            if not response_started:
                self.send_error(502)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--port", type=int, default=11435)
    args = parser.parse_args()
    token = args.token_file.read_bytes().strip()
    if len(token) < 32:
        parser.error("A token of at least 32 bytes is required.")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Gateway) as server:
        server.authorization = b"Bearer " + token
        server.serve_forever()
