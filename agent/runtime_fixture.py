"""Synthetic upstream used only by the opt-in container integration test."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlsplit(self.path).path == "/api/v1/datasets/precipitation":
            return self.reply({"provider": "local", "coverage_verified": True, "fixture": True})
        self.send_error(404)

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self.send_error(404)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if body.get("model") != "fixture-model" or not self.headers.get("Authorization", "").startswith("Bearer "):
            return self.send_error(400)
        if body.get("stream"):
            chunks = [
                {"id": "chatcmpl-fixture", "object": "chat.completion.chunk", "created": 0,
                 "model": "fixture-model", "choices": [{"index": 0, "finish_reason": None,
                 "delta": {"role": "assistant", "content": "Synthetic integration response."}}]},
                {"id": "chatcmpl-fixture", "object": "chat.completion.chunk", "created": 0,
                 "model": "fixture-model", "choices": [{"index": 0, "finish_reason": "stop", "delta": {}}]},
            ]
            raw = ("".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks) + "data: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        return self.reply({"id": "chatcmpl-fixture", "object": "chat.completion", "created": 0,
            "model": "fixture-model", "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": "Synthetic integration response."}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
