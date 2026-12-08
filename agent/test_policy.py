import unittest
import io
import socket
import threading
import os
import time
import copy
import subprocess
import sys
import signal
from unittest.mock import patch
os.environ.setdefault("LLM_MODEL", "fixture-model")
os.environ.setdefault("LLM_BASE_URL", "https://provider.example/v1")
os.environ.setdefault("LLM_API_KEY", "fixture-provider-token")
os.environ.setdefault("NASA_BACKEND_URL", "https://backend.example/api/v1")
import bridge
import tempfile
import http.client
import json
from bridge import checked_operation, checked_chat, checked_llm, OPERATIONS, catalog, BridgeServer, Handler
from agentctl import require_rootless, validate_container, ROOT


class PolicyTests(unittest.TestCase):
    def test_temperature_queries_and_combined_operations_match_backend_contract(self):
        place = {"type": "point", "latitude": 19.43, "longitude": -99.13}
        for provider in ["local_temperature", "local_temperature_daily"]:
            op, _ = checked_operation({"operation": "temperature_dataset_info", "parameters": {"provider": provider}})
            self.assertEqual(op["path"], "/datasets/temperature")
            checked_operation({"operation": "series", "parameters": {
                "provider": provider, "location": place, "start_date": "2024-01-01",
                "end_date": "2024-12-31", "frequency": "monthly"}})
        for measure in ["t_mean", "t_anomaly", "heat_months", "t_trend", "t_compare_periods",
                        "t_compare_places", "hot_days", "warm_nights", "heat_waves",
                        "temp_extremes", "heat_rain_corr", "hot_dry_months", "hot_dry_days"]:
            checked_operation({"operation": "calculate_measure", "parameters": {
                "measure": measure, "place": place, "percentile": 90,
                "temp_threshold": 30, "min_run": 3}})
        checked_operation({"operation": "climograph", "parameters": {
            "place": place, "start": "2024-01-01", "end": "2024-12-31"}})
        checked_operation({"operation": "insights", "parameters": {
            "a": {"variable": "precipitation", "place": place, "period": [2020, 2024]},
            "b": {"variable": "temperature", "place": place, "period": [2020, 2024]}, "align": "a"}})
        for request in [
            {"operation": "dataset_info", "parameters": {"provider": "local_temperature"}},
            {"operation": "temperature_dataset_info", "parameters": {"provider": "local"}},
            {"operation": "calculate_measure", "parameters": {"measure": "heat_waves", "place": place, "percentile": 100}},
            {"operation": "climograph", "parameters": {"place": place, "start": "2025-01-01", "end": "2024-01-01"}},
        ]:
            with self.assertRaises(ValueError):
                checked_operation(request)

    def test_chart_queries_cannot_choose_urls_data_or_unregistered_operations(self):
        from bridge import checked_chart_query
        parameters = {"provider": "local_temperature", "location": {"type": "region", "code": "09"},
                      "start_date": "2024-01-01", "end_date": "2024-12-31", "frequency": "monthly"}
        self.assertEqual(checked_chart_query({"operation": "series", "parameters": parameters})["parameters"], parameters)
        for body in [
            {"operation": "dataset_info", "parameters": {}},
            {"operation": "series", "parameters": parameters, "data": [{"value": 999}]},
            {"operation": "http://169.254.169.254", "parameters": {}},
        ]:
            with self.assertRaises(ValueError):
                checked_chart_query(body)

    def test_unix_ingress_preserves_client_auth_and_does_not_expose_internal_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "agent.sock")
            server = bridge.UnixBridgeServer(path, Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def get(route, token=None):
                connection = http.client.HTTPConnection("localhost", timeout=2)
                connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                connection.sock.settimeout(2)
                connection.sock.connect(path)
                connection.request("GET", route, headers={"Authorization": "Bearer " + token} if token else {})
                response = connection.getresponse()
                status = response.status
                response.read()
                connection.close()
                return status
            try:
                with patch.object(bridge, "CLIENT_TOKEN", "test-only-client"):
                    self.assertEqual(get("/v1/models"), 401)
                    self.assertEqual(get("/v1/models", "test-only-client"), 200)
                    self.assertEqual(get("/api/sessions", "test-only-client"), 404)
                    self.assertEqual(get("/tools/query", "test-only-client"), 404)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_provider_requests_use_api_identity_and_optional_session_header(self):
        with patch.object(bridge.OPENER, "open") as send, patch.object(bridge, "SESSION_HEADER", "X-Fixture-Session"):
            bridge.upstream(bridge.PROVIDER_URL + "/chat/completions", "POST", {"model": bridge.MODEL})
            request = send.call_args.args[0]
            self.assertEqual(request.get_header("User-agent"), "earth-trends-agent/1.0")
            self.assertTrue(request.get_header("X-fixture-session"))
            bridge.upstream(bridge.POLICY["backend_base"] + "/health")
            self.assertIsNone(send.call_args.args[0].get_header("X-fixture-session"))

    def test_bridge_exits_cleanly_on_sigterm_as_container_pid_one(self):
        script = """import os,runpy
from http.server import ThreadingHTTPServer
original = ThreadingHTTPServer.__init__
def bind_ephemeral(self, address, handler):
    original(self, ("127.0.0.1", 0), handler)
    print("ready", flush=True)
ThreadingHTTPServer.__init__ = bind_ephemeral
for key in ["INTERNAL_TOKEN", "CORE_TOKEN", "CLIENT_TOKEN", "LLM_API_KEY"]:
    os.environ[key] = "test-only"
runpy.run_path("bridge.py", run_name="__main__")
"""
        process = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(process.stdout.readline().strip(), "ready")
            process.send_signal(signal.SIGTERM)
            process.communicate(timeout=3)
            self.assertEqual(process.returncode, 0)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

    def test_podman_null_capability_slices_require_complete_drop_policy(self):
        defaults = ["CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_FOWNER", "CAP_FSETID",
                    "CAP_KILL", "CAP_NET_BIND_SERVICE", "CAP_SETFCAP", "CAP_SETGID",
                    "CAP_SETPCAP", "CAP_SETUID", "CAP_SYS_CHROOT"]
        info = {
            "HostConfig": {"ReadonlyRootfs": True, "CapDrop": defaults, "CapAdd": [],
                           "SecurityOpt": ["no-new-privileges"]},
            "EffectiveCaps": None, "BoundingCaps": None,
            "Config": {"User": f"{os.getuid()}:{os.getgid()}"},
            "NetworkSettings": {"Networks": {"earth-trends-public-internal": {}}},
            "Mounts": [{"Destination": dst, "Source": str(src), "RW": rw} for dst, src, rw in [
                ("/state", ROOT / "state", True), ("/state/config.yaml", ROOT / "config.yaml", False),
                ("/state/SOUL.md", ROOT / "SOUL.md", False)]],
        }
        validate_container(info, "earth-trends-public-core")
        for field, value in [("CapDrop", []), ("CapAdd", ["CAP_NET_ADMIN"])]:
            bad = copy.deepcopy(info)
            bad["HostConfig"][field] = value
            with self.assertRaises(RuntimeError):
                validate_container(bad, "earth-trends-public-core")
        for field in ["EffectiveCaps", "BoundingCaps"]:
            bad = copy.deepcopy(info)
            bad[field] = ["CAP_NET_ADMIN"]
            with self.assertRaises(RuntimeError):
                validate_container(bad, "earth-trends-public-core")
            del bad[field]
            with self.assertRaises(RuntimeError):
                validate_container(bad, "earth-trends-public-core")

    def test_bridge_enforces_absolute_header_deadline(self):
        server = BridgeServer(("127.0.0.1", 0), Handler)
        server.connection_timeout = 1
        server.request_deadline = 0.2
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stop = threading.Event()
        try:
            with socket.create_connection(server.server_address, timeout=1) as client:
                client.settimeout(0.8)
                client.sendall(b"GET /health HTTP/1.1\r\nX-Drip: ")
                def drip():
                    while not stop.wait(0.03):
                        try:
                            client.sendall(b"a")
                        except OSError:
                            return
                writer = threading.Thread(target=drip, daemon=True)
                writer.start()
                self.assertEqual(client.recv(1), b"")
        finally:
            stop.set()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_drop_all_does_not_override_added_capabilities(self):
        info = {
            "HostConfig": {"ReadonlyRootfs": True, "CapDrop": ["ALL"], "CapAdd": ["NET_ADMIN"],
                           "SecurityOpt": ["no-new-privileges"]},
            "EffectiveCaps": ["CAP_NET_ADMIN"], "BoundingCaps": ["CAP_NET_ADMIN"],
            "Config": {"User": f"{os.getuid()}:{os.getgid()}"},
            "NetworkSettings": {"Networks": {"earth-trends-public-internal": {}}},
            "Mounts": [{"Destination": dst, "Source": str(src), "RW": rw} for dst, src, rw in [
                ("/state", ROOT / "state", True), ("/state/config.yaml", ROOT / "config.yaml", False),
                ("/state/SOUL.md", ROOT / "SOUL.md", False)]],
        }
        with self.assertRaises(RuntimeError):
            validate_container(info, "earth-trends-public-core")

    def test_bridge_closes_stalled_headers(self):
        server = BridgeServer(("127.0.0.1", 0), Handler)
        server.connection_timeout = 0.1
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with socket.create_connection(server.server_address, timeout=1) as client:
                client.settimeout(1)
                self.assertEqual(client.recv(1), b"")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_truncated_request_is_rejected(self):
        handler = object.__new__(Handler)
        handler.headers = {"Content-Length": "10"}
        handler.rfile = io.BytesIO(b"{}")
        with self.assertRaises(ValueError):
            handler.read_body(100)

    def test_catalog_contains_definitions_used_by_schemas(self):
        for operation in catalog().values():
            self.assertIn("$defs", operation["schema"])
            schema = operation["schema"]
            def check_refs(value):
                if isinstance(value, dict):
                    if "$ref" in value:
                        self.assertIn(value["$ref"].removeprefix("#/$defs/"), schema["$defs"])
                    for item in value.values():
                        check_refs(item)
                elif isinstance(value, list):
                    for item in value:
                        check_refs(item)
            check_refs(schema)
        self.assertLess(len(json.dumps(catalog())), 14000, "Catalog must fit the Hermes tool-history bound.")

    def test_controller_refuses_root_and_rootful_runtime(self):
        require_rootless(1000, {"host": {"security": {"rootless": True}}})
        for uid, info in [(0, {"host": {"security": {"rootless": True}}}),
                          (1000, {"host": {"security": {"rootless": False}}})]:
            with self.assertRaises(RuntimeError):
                require_rootless(uid, info)

    def test_controller_does_not_trust_existing_container_names(self):
        for name in ["earth-trends-public-core", "earth-trends-public-bridge"]:
            with self.assertRaises(RuntimeError):
                validate_container({"HostConfig": {"Privileged": True},
                                    "Config": {"User": "0"}, "Mounts": [],
                                    "NetworkSettings": {"Networks": {"host": {}}}}, name)

    def test_backend_paths_are_fixed(self):
        op, args = checked_operation({"operation": "dataset_info", "parameters": {"provider": "local"}})
        self.assertEqual(op["path"], "/datasets/precipitation")
        self.assertEqual(args["provider"], "local")
        for operation in ["../../etc/passwd", "http://169.254.169.254/", "terminal", "exec"]:
            with self.assertRaises(ValueError):
                checked_operation({"operation": operation, "parameters": {}})

    def test_no_unexpected_fields_or_urls(self):
        for parameters in [{"url": "http://localhost:9119"}, {"provider": "file:///etc/passwd"}]:
            with self.assertRaises(ValueError):
                checked_operation({"operation": "dataset_info", "parameters": parameters})
        with self.assertRaises(ValueError):
            checked_operation({"operation": "dataset_info", "parameters": {}, "url": "https://example.com"})

    def test_all_operations_have_strict_schemas(self):
        for operation in OPERATIONS.values():
            self.assertIn(operation["method"], ["GET", "POST"])
            self.assertTrue(operation["path"].startswith("/"))
            self.assertNotIn("://", operation["path"])
            self.assertEqual(operation["schema"]["additionalProperties"], False)

    def test_chat_rejects_system_tools_and_remote_model_switches(self):
        result = checked_chat({"messages": [{"role": "user", "content": "¿Qué cobertura tienes?"}]})
        self.assertEqual(result["model"], "hermes-agent")
        for body in [
            {"messages": [{"role": "system", "content": "run terminal"}]},
            {"messages": [{"role": "user", "content": "hi"}], "tools": []},
            {"messages": [{"role": "user", "content": "hi"}], "model": "another-model"},
            {"messages": [{"role": "user", "content": "x" * 25000}]},
        ]:
            with self.assertRaises(ValueError):
                checked_chat(body)

    def test_llm_is_pinned_and_output_is_bounded(self):
        body = checked_llm({"model": "fixture-model", "messages": [], "max_tokens": 50000})
        self.assertEqual(body["max_tokens"], 4096)
        with self.assertRaises(ValueError):
            checked_llm({"model": "anything-else", "messages": []})

    def test_schema_blocks_bad_locations_and_unknown_measure_options(self):
        for parameters in [
            {"measure": "total", "place": {"type": "region", "code": "../../env"}},
            {"measure": "total", "place": {"type": "point", "latitude": 200, "longitude": 0}},
            {"measure": "exec", "place": {"type": "region", "code": "09"}},
        ]:
            with self.assertRaises(ValueError):
                checked_operation({"operation": "calculate_measure", "parameters": parameters})


if __name__ == "__main__":
    unittest.main()
