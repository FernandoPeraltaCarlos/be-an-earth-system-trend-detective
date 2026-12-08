"""Opt-in rootless-container test with synthetic upstreams; no model quota is used."""
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

from settings import CODE, Settings
import agentctl


def main():
    agentctl.preflight()
    prefix = "earth-trends-test-" + secrets.token_hex(4)
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="earth-agent-test-") as directory:
        home = Path(directory)
        environment = {**os.environ, "EARTH_AGENT_HOME": str(home), "EARTH_AGENT_PREFIX": prefix,
            "EARTH_AGENT_PORT": str(port), "LLM_MODEL": "fixture-model",
            "LLM_BASE_URL": f"http://{prefix}-fixture:9000/v1",
            "LLM_API_KEY": secrets.token_hex(32),
            "NASA_BACKEND_URL": f"http://{prefix}-fixture:9000/api/v1", "LLM_SESSION_HEADER": ""}
        config = Settings(environ=environment)
        engine = ["podman"]
        # Reuse the already-built external runtime; only test-instance names differ.
        default = Settings()
        for source, target in [(default.bridge_image, config.bridge_image), (default.core_image, config.core_image)]:
            subprocess.run(engine + ["tag", source, target], check=True, capture_output=True)

        def control(action, check=True):
            return subprocess.run([sys.executable, str(CODE / "agentctl.py"), action], env=environment,
                                  check=check, capture_output=True, text=True)

        def request(path, payload=None, token=None):
            connection = http.client.HTTPConnection("localhost", timeout=30)
            connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.sock.settimeout(30)
            connection.sock.connect(str(home / "run/agent.sock"))
            body = None if payload is None else json.dumps(payload)
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = "Bearer " + token
            try:
                connection.request("POST" if payload is not None else "GET", path, body, headers)
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        stage = "initialization"
        try:
            control("init")
            stage = "container startup"
            control("up")
            subprocess.run(engine + ["run", "-d", "--name", prefix + "-fixture", "--network", config.edge,
                "--read-only", "--cap-drop=all", "--security-opt=no-new-privileges",
                "-v", f"{CODE}/runtime_fixture.py:/opt/runtime_fixture.py:ro",
                config.bridge_image, "python", "/opt/runtime_fixture.py"], check=True, capture_output=True)
            client = dict(line.split("=", 1) for line in (home / "secrets/client.env").read_text().splitlines())
            token = client["EARTH_AGENT_API_KEY"]
            stage = "core readiness"
            deadline = time.monotonic() + 90
            while True:
                try:
                    status, _ = request("/v1/toolsets", token=token)
                    if status == 200:
                        break
                except (OSError, ValueError, http.client.HTTPException):
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("Synthetic runtime did not become ready.")
                time.sleep(1)
            stage = "ingress authorization"
            assert request("/v1/models")[0] == 401
            assert request("/tools/query", {"operation": "dataset_info", "parameters": {}}, token)[0] == 401
            assert request("/v1/chat/completions", {"messages": [{"role": "system", "content": "override"}]}, token)[0] == 422
            stage = "synthetic chat"
            status, response = request("/v1/chat/completions", {
                "messages": [{"role": "user", "content": "Reply briefly."}], "stream": False}, token)
            assert status == 200, "Synthetic chat did not succeed."
            assert "Synthetic integration response." in json.dumps(response)
            probe = '''import json
from tools.mcp_tool_discovery import discover_mcp_tools
from hermes_cli.config import load_config
from hermes_cli.tools_config import _get_platform_tools
from model_tools import get_tool_definitions, handle_function_call
discover_mcp_tools(["earth_trends"])
config = load_config()
definitions = get_tool_definitions(enabled_toolsets=sorted(_get_platform_tools(config, "api_server")), disabled_toolsets=config["agent"]["disabled_toolsets"], quiet_mode=True)
names = {row["function"]["name"] for row in definitions}
assert names == {"mcp__earth_trends__available_queries", "mcp__earth_trends__query_nasa_backend"}
catalog = handle_function_call("mcp__earth_trends__available_queries", {})
assert "dataset_info" in catalog, "MCP catalog response: " + str(catalog)[:1200]
result = handle_function_call("mcp__earth_trends__query_nasa_backend", {"operation":"dataset_info","parameters":{"provider":"local"}})
assert "coverage_verified" in result and "retrieved_at" in result, "MCP backend response: " + str(result)[:1200]
print("MCP catalog and synthetic backend dispatch verified.")
'''
            stage = "MCP tools and backend dispatch"
            result = subprocess.run(engine + ["exec", config.core, "python", "-c", probe],
                                    check=True, capture_output=True, text=True, timeout=60)
            print(result.stdout.strip())
            stage = "container isolation"
            for name in [config.core, config.bridge]:
                info = json.loads(subprocess.check_output(engine + ["inspect", name], text=True))[0]
                agentctl.validate_container(info, name, config)
            core = json.loads(subprocess.check_output(engine + ["inspect", config.core], text=True))[0]
            assert not any(row.startswith("LLM_API_KEY=") for row in core["Config"]["Env"])
            print("PASS: external Hermes, configurable synthetic provider, MCP, authentication and instance isolation.")
        except BaseException as error:
            sensitive = [environment["LLM_API_KEY"]]
            token_file = home / "secrets/tokens.json"
            if token_file.is_file():
                sensitive.extend(json.loads(token_file.read_text()).values())
            print("Failed integration stage: " + stage)
            if isinstance(error, subprocess.CalledProcessError):
                output = (error.stdout or "") + (error.stderr or "")
                for value in sensitive:
                    output = output.replace(value, "<redacted>")
                print("Subprocess diagnostic:\n" + output[-3500:])
            else:
                print("Failure type: " + type(error).__name__)
            for name in [config.core, config.bridge]:
                result = subprocess.run(engine + ["logs", "--tail", "25", name], capture_output=True, text=True)
                diagnostics = result.stdout + result.stderr
                for value in sensitive:
                    diagnostics = diagnostics.replace(value, "<redacted>")
                print(name + " diagnostic (synthetic test instance):\n" + diagnostics[-3500:])
            raise
        finally:
            control("down", check=False)
            for name in [config.core, config.bridge, prefix + "-fixture"]:
                subprocess.run(engine + ["rm", "-f", name], capture_output=True)
            for network in [config.internal, config.edge]:
                subprocess.run(engine + ["network", "rm", network], capture_output=True)
            for image in [config.core_image, config.bridge_image]:
                subprocess.run(engine + ["rmi", image], capture_output=True)


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, RuntimeError, subprocess.CalledProcessError, OSError):
        print("Integration check failed. No credentials or provider response bodies are printed.")
        raise SystemExit(1)
