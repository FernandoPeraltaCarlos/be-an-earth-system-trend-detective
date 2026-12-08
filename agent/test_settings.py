import contextlib
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import agentctl
import bridge
from settings import Settings, base_url


def configured(home, **extra):
    return Settings(home=home, environ={
        "LLM_BASE_URL": "https://provider.example/v1", "LLM_MODEL": "fixture-model",
        "LLM_API_KEY": "fixture-provider-token", "NASA_BACKEND_URL": "https://backend.example/api/v1",
        **extra,
    })


class SettingsTests(unittest.TestCase):
    def test_missing_operator_settings_fail_without_printing_values(self):
        with tempfile.TemporaryDirectory() as home:
            with self.assertRaisesRegex(ValueError, "LLM_MODEL"):
                Settings(home=home, environ={}).validate()

    def test_provider_and_backend_urls_are_operator_only_and_validated(self):
        for value in ["file:///etc/passwd", "https://user:password@provider.example/v1",
                      "https://provider.example/v1?token=unsafe", "https://provider.example/#fragment",
                      "https://provider.example/\nheader"]:
            with self.assertRaises(ValueError):
                base_url(value, "LLM_BASE_URL")
        self.assertEqual(base_url("https://provider.example/v1/", "LLM_BASE_URL"), "https://provider.example/v1")

    def test_each_instance_has_independent_names_and_port(self):
        with tempfile.TemporaryDirectory() as home:
            config = configured(home, EARTH_AGENT_PREFIX="earth-test-one", EARTH_AGENT_PORT="18643")
            self.assertEqual(config.core, "earth-test-one-core")
            self.assertEqual(config.port, 18643)
            self.assertNotEqual(config.core, "earth-agent-core")
            for prefix in ["--privileged", "host;command", "UPPERCASE", "a/b"]:
                with self.assertRaises(ValueError):
                    configured(home, EARTH_AGENT_PREFIX=prefix)

    def test_session_header_cannot_replace_authentication_or_inject_headers(self):
        with tempfile.TemporaryDirectory() as home:
            for header in ["Authorization", "Host", "Content-Length", "X-Session\r\nBad"]:
                with self.assertRaises(ValueError):
                    configured(home, LLM_SESSION_HEADER=header)
            self.assertEqual(configured(home, LLM_SESSION_HEADER="X-Session-ID").session_header, "X-Session-ID")

    def test_init_creates_private_distinct_tokens_and_never_shares_provider_key_with_core(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            home = Path(directory)
            config = configured(home)
            agentctl.initialize(config)
            tokens = json.loads((home / "secrets/tokens.json").read_text())
            self.assertEqual(len(set(tokens.values())), 3)
            self.assertTrue(all(len(value) >= 64 for value in tokens.values()))
            for path in [home / "config.yaml", *(home / "secrets").iterdir()]:
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((home / "secrets").stat().st_mode), 0o700)
            self.assertNotIn(config.provider_key, (home / "secrets/core.env").read_text())
            self.assertNotIn(config.provider_key, (home / "secrets/client.env").read_text())
            self.assertIn(config.provider_key, (home / "secrets/bridge.env").read_text())
            self.assertIn(tokens["internal"], (home / "config.yaml").read_text())
            self.assertIn('EARTH_AGENT_BRIDGE_URL: "http://' + config.bridge + ':8080"',
                          (home / "config.yaml").read_text())
            self.assertNotIn(tokens["client"], (home / "secrets/core.env").read_text())
            agentctl.initialize(configured(home, LLM_MODEL="another-fixture-model"))
            self.assertEqual(tokens, json.loads((home / "secrets/tokens.json").read_text()))
            self.assertIn("another-fixture-model", (home / "config.yaml").read_text())

    def test_init_refuses_symlinked_private_directories(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as outside:
            (Path(home) / "secrets").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(RuntimeError):
                agentctl.initialize(configured(home))
            self.assertEqual(list(Path(outside).iterdir()), [])

    def test_private_writer_refuses_a_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            real = Path(directory) / "real"
            real.write_text("unchanged")
            link = Path(directory) / "link"
            link.symlink_to(real)
            with self.assertRaises(RuntimeError):
                agentctl.private_write(link, "replacement")
            self.assertEqual(real.read_text(), "unchanged")

    def test_environment_overrides_only_the_instance_env_file(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, ".env").write_text("LLM_MODEL=file-model\nEARTH_AGENT_PORT=18643\n")
            config = configured(directory, LLM_MODEL="environment-model")
            self.assertEqual(config.model, "environment-model")
            self.assertEqual(config.port, 18643)

    def test_unowned_container_is_never_stopped(self):
        with patch.object(agentctl, "preflight"), patch.object(agentctl, "exists", return_value=True), \
                patch.object(agentctl, "run") as run:
            run.return_value.stdout = json.dumps([{"HostConfig": {"Privileged": True}}])
            with self.assertRaises(RuntimeError):
                agentctl.down()
            self.assertTrue(all(call.args[0] == "inspect" for call in run.call_args_list))

    def test_requested_model_cannot_replace_operator_model_or_url(self):
        with patch.object(bridge, "MODEL", "operator-model"):
            self.assertEqual(bridge.checked_llm({"model": "operator-model", "base_url": "https://other.example"}),
                             {"model": "operator-model", "max_tokens": 4096})
            with self.assertRaises(ValueError):
                bridge.checked_llm({"model": "caller-model"})


if __name__ == "__main__":
    unittest.main()
