"""Narrow data/LLM/ingress bridge. Never accepts caller-selected URLs or paths."""
import datetime as dt
import hmac
import json
import os
from pathlib import Path
import socket
import signal
import threading
import time
import unicodedata
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from settings import Settings

POLICY = json.loads(Path(os.environ.get("OPERATIONS_FILE", Path(__file__).with_name("operations.json"))).read_text())
POLICY["backend_base"] = os.environ.get("NASA_BACKEND_URL", "").rstrip("/")
OPERATIONS = POLICY["operations"]
MODEL = os.environ.get("LLM_MODEL", "")
PROVIDER_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/")
CORE_URL = os.environ.get("CORE_URL", "http://earth-trends-public-core:8642")
INTERNAL_TOKEN = os.environ.get("INTERNAL_TOKEN", "")
CORE_TOKEN = os.environ.get("CORE_TOKEN", "")
CLIENT_TOKEN = os.environ.get("CLIENT_TOKEN", "")
PROVIDER_KEY = os.environ.get("LLM_API_KEY", "")
SESSION_HEADER = os.environ.get("LLM_SESSION_HEADER", "")
CALL_SLOTS = threading.BoundedSemaphore(1)
PROVIDER_SESSION = "earth-trends-" + uuid.uuid4().hex


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = build_opener(NoRedirect)
def catalog():
    def required_defs(schema):
        found = {}
        def walk(value):
            if isinstance(value, dict):
                if "$ref" in value:
                    key = value["$ref"].removeprefix("#/$defs/")
                    if key not in found:
                        found[key] = POLICY["$defs"][key]
                        walk(found[key])
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
        walk(schema)
        return found
    return {name: {**op, "schema": {**op["schema"], "$defs": required_defs(op["schema"])}}
            for name, op in OPERATIONS.items()}


class BridgeServer(ThreadingHTTPServer):
    connection_timeout = 10
    request_deadline = 15
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        self.connection_slots = threading.BoundedSemaphore(16)
        super().__init__(*args, **kwargs)

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(self.connection_timeout)
        return request, address

    def process_request(self, request, client_address):
        if not self.connection_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.connection_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connection_slots.release()


class UnixBridgeServer(BridgeServer):
    address_family = socket.AF_UNIX

    def server_bind(self):
        self.socket.bind(self.server_address)
        self.server_name = "localhost"
        self.server_port = 0


def checked_operation(body):
    if not isinstance(body, dict) or set(body) - {"operation", "parameters"}:
        raise ValueError("Unexpected request fields.")
    name = body.get("operation")
    if not isinstance(name, str) or name not in OPERATIONS:
        raise ValueError("Operation not allowed.")
    op = OPERATIONS[name]
    args = body.get("parameters", {})
    schema = {**op["schema"], "$defs": POLICY["$defs"]}
    try:
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(args)
    except ValidationError:
        raise ValueError("Invalid parameters for this operation.") from None
    for key in ["period", "baseline", "a", "b"]:
        if key in args and isinstance(args[key], list) and args[key][0] > args[key][1]:
            raise ValueError("Years must be ordered.")
    if name == "insights":
        for side in ("a", "b"):
            years = args[side].get("period")
            if years and years[0] > years[1]:
                raise ValueError("Panel years must be ordered.")
    if name == "climograph":
        first, last = dt.date.fromisoformat(args["start"]), dt.date.fromisoformat(args["end"])
        if first > last or (last - first).days > 365 * 50:
            raise ValueError("Invalid or excessive climograph period.")
    if name == "series":
        first, last = dt.date.fromisoformat(args["start_date"]), dt.date.fromisoformat(args["end_date"])
        if first > last or (last - first).days > 365 * 50:
            raise ValueError("Invalid or excessive date range.")
        if args["frequency"] == "daily" and (last - first).days > 366:
            raise ValueError("Daily series are limited to 366 days; request monthly or annual data.")
    return op, args.copy()


def checked_chart_query(body):
    checked_operation(body)
    if body["operation"] not in ("series", "climograph"):
        raise ValueError("Only series and climograph queries can produce charts.")
    return body


def checked_chat(body):
    if not isinstance(body, dict) or set(body) - {"messages", "stream"}:
        raise ValueError("Only messages and stream are accepted. Model and tools are server-controlled.")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 24:
        raise ValueError("Provide 1–24 messages.")
    for row in messages:
        if not isinstance(row, dict) or set(row) != {"role", "content"}:
            raise ValueError("Invalid message.")
        if row["role"] not in ("user", "assistant") or not isinstance(row["content"], str):
            raise ValueError("Only user/assistant text messages are allowed.")
    if sum(len(row["content"]) for row in messages) > 20000 or messages[-1]["role"] != "user":
        raise ValueError("Conversation too large or missing final user message.")
    if "stream" in body and not isinstance(body["stream"], bool):
        raise ValueError("stream must be boolean.")
    return {"model": "hermes-agent", "messages": messages, "stream": body.get("stream", False)}


def checked_llm(body):
    if not isinstance(body, dict) or body.get("model") != MODEL:
        raise ValueError("Only the configured model is allowed.")
    result = body.copy()
    result["max_tokens"] = min(int(result.pop("max_completion_tokens", result.get("max_tokens", 4096))), 4096)
    result.pop("base_url", None)
    return result


def normalize(value):
    return "".join(char for char in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(char))


def upstream(url, method="GET", body=None, token=None, timeout=150):
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": "earth-trends-agent/1.0"}
    if SESSION_HEADER and PROVIDER_URL and url.startswith(PROVIDER_URL + "/"):
        headers[SESSION_HEADER] = PROVIDER_SESSION
    if token:
        headers["Authorization"] = "Bearer " + token
    return OPENER.open(Request(url, data=json.dumps(body, allow_nan=False).encode() if body is not None else None,
                               headers=headers, method=method), timeout=timeout)


def query_backend(body):
    op, args = checked_operation(body)
    query = args.pop("query", None) if op.get("transform") == "find_places" else None
    url = POLICY["backend_base"].rstrip("/") + op["path"]
    if op["method"] == "GET" and args:
        url += "?" + urlencode(args)
    with upstream(url, op["method"], args if op["method"] == "POST" else None) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError("Backend response too large; narrow the query.")
    result = json.loads(raw)
    if query is not None:
        rows = [result["country"]]
        for state in result["states"]:
            rows.append({k: v for k, v in state.items() if k != "municipalities"})
            rows.extend({**item, "state": state["name"]} for item in state["municipalities"])
        result = [row for row in rows if normalize(query) in normalize(row["name"])
                  or query == row["code"]][:10]
    if len(json.dumps(result)) > 180000:
        raise ValueError("Result too large for the agent. Request a shorter period or coarser frequency.")
    return {"source": "NASA project backend", "operation": body["operation"],
            "retrieved_at": dt.datetime.now(dt.timezone.utc).isoformat(), "data": result}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle_one_request(self):
        self.input_expired = False
        def expire():
            self.input_expired = True
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.input_timer = threading.Timer(self.server.request_deadline, expire)
        self.input_timer.daemon = True
        self.input_timer.start()
        try:
            super().handle_one_request()
        finally:
            self.input_timer.cancel()

    def log_message(self, *args):
        pass  # Do not persist queries, provider tokens or generated answers in access logs.

    def authorized(self, token):
        return bool(token) and hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token)

    def reply(self, status, data):
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def read_body(self, limit):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > limit or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise ValueError("Invalid request size.")
        raw = self.rfile.read(length)
        if len(raw) != length or getattr(self, "input_expired", False):
            self.close_connection = True
            raise ValueError("Truncated request body.")
        if hasattr(self, "input_timer"):
            self.input_timer.cancel()
        return json.loads(raw)

    def do_GET(self):
        if self.input_expired:
            return
        self.input_timer.cancel()
        if self.path == "/health":
            return self.reply(200, {"status": "ok", "service": "earth-trends-agent-bridge"})
        if not self.authorized(CLIENT_TOKEN):
            return self.reply(401, {"error": "Unauthorized"})
        if self.path == "/v1/models":
            return self.reply(200, {"object": "list", "data": [{"id": "earth-trends", "object": "model"}]})
        if self.path == "/operations":
            return self.reply(200, catalog())
        if self.path == "/v1/toolsets":
            try:
                with upstream(CORE_URL + "/v1/toolsets", token=CORE_TOKEN) as response:
                    return self.reply(200, json.load(response))
            except Exception:
                return self.reply(502, {"error": "Agent not ready."})
        return self.reply(404, {"error": "Not found"})

    def relay(self, response):
        self.send_response(response.status)
        self.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        while chunk := response.read1(8192):
            self.wfile.write(chunk)
            self.wfile.flush()

    def do_POST(self):
        if self.input_expired:
            return
        internal = self.path in ("/tools/query", "/tools/catalog", "/llm/v1/chat/completions")
        if not self.authorized(INTERNAL_TOKEN if internal else CLIENT_TOKEN):
            self.close_connection = True  # The unauthorized request body is intentionally not consumed.
            return self.reply(401, {"error": "Unauthorized"})
        try:
            body = self.read_body(1_000_000 if internal else 65000)
            if self.path == "/tools/catalog":
                return self.reply(200, catalog())
            if self.path == "/tools/query":
                return self.reply(200, query_backend(body))
            if self.path == "/v1/chart":
                return self.reply(200, query_backend(checked_chart_query(body)))
            if self.path == "/llm/v1/chat/completions":
                with upstream(PROVIDER_URL + "/chat/completions", "POST", checked_llm(body), PROVIDER_KEY) as response:
                    return self.relay(response)
            if self.path == "/v1/chat/completions":
                request = checked_chat(body)
                if not CALL_SLOTS.acquire(blocking=False):
                    return self.reply(429, {"error": "One active conversation allowed. Retry later."})
                try:
                    global PROVIDER_SESSION
                    PROVIDER_SESSION = "earth-trends-" + uuid.uuid4().hex
                    with upstream(CORE_URL + "/v1/chat/completions", "POST", request, CORE_TOKEN, timeout=240) as response:
                        return self.relay(response)
                finally:
                    CALL_SLOTS.release()
            return self.reply(404, {"error": "Not found"})
        except HTTPError as error:
            # Never relay upstream errors that could contain credentials/configuration.
            return self.reply(error.code if error.code in (400, 401, 403, 404, 422, 429) else 502,
                              {"error": "Backend/provider rejected the request.", "upstream_status": error.code})
        except (ValueError, KeyError, TypeError) as error:
            return self.reply(422, {"error": str(error)[:300]})
        except (OSError, TimeoutError, socket.timeout):
            return self.reply(502, {"error": "Upstream unavailable."})


if __name__ == "__main__":
    Settings().validate()
    if not all([INTERNAL_TOKEN, CORE_TOKEN, CLIENT_TOKEN, PROVIDER_KEY]):
        raise SystemExit("Required runtime credentials missing.")
    def stop_server(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop_server)
    server = BridgeServer(("0.0.0.0", 8080), Handler)
    server.daemon_threads = True
    unix_server = None
    socket_path = os.environ.get("BRIDGE_UNIX_SOCKET")
    try:
        if socket_path:
            path = Path(socket_path)
            if path.is_symlink() or (path.exists() and not path.is_socket()):
                raise RuntimeError("Refusing to replace a non-socket ingress path.")
            path.unlink(missing_ok=True)
            unix_server = UnixBridgeServer(socket_path, Handler)
            # Docker's non-root UID is mapped differently from Podman's keep-id UID.
            # The parent agent directory is private; bearer authentication is mandatory.
            path.chmod(0o666)
            threading.Thread(target=unix_server.serve_forever, daemon=True).start()
        server.serve_forever()
    finally:
        if unix_server is not None:
            unix_server.shutdown()
            unix_server.server_close()
            Path(socket_path).unlink(missing_ok=True)
        server.server_close()
