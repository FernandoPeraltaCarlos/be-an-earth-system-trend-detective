"""Operator configuration; never reads a user's personal agent configuration."""
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

CODE = Path(__file__).resolve().parent
HERMES_REVISION = "d87e7536e042a9d0668e88d8762769db41018189"


def read_env(path):
    values = {}
    if not path.is_file():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise ValueError("Invalid environment file entry.")
        values[key] = value.strip().strip("\"'")
    return values


def base_url(value, name):
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or any(ord(char) < 33 for char in value)):
        raise ValueError(name + " must be an HTTP(S) base URL without credentials, query or fragment.")
    return value.rstrip("/")


class Settings:
    def __init__(self, home=None, environ=None):
        environ = os.environ if environ is None else environ
        self.home = Path(home or environ.get("EARTH_AGENT_HOME", CODE)).resolve()
        values = {**read_env(self.home / ".env"), **environ}
        self.prefix = values.get("EARTH_AGENT_PREFIX", "earth-trends-public")
        if not re.fullmatch(r"[a-z][a-z0-9-]{2,39}", self.prefix):
            raise ValueError("EARTH_AGENT_PREFIX must be a lowercase resource name, 3–40 characters.")
        self.port = int(values.get("EARTH_AGENT_PORT", "8644"))
        if not 1024 <= self.port <= 65535:
            raise ValueError("EARTH_AGENT_PORT must be between 1024 and 65535.")
        self.model = values.get("LLM_MODEL", "")
        self.provider_url = values.get("LLM_BASE_URL", "")
        self.provider_key = values.get("LLM_API_KEY", "")
        self.backend_url = values.get("NASA_BACKEND_URL", "")
        self.session_header = values.get("LLM_SESSION_HEADER", "")
        if self.session_header and (not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,63}", self.session_header)
                or self.session_header.lower() in {"authorization", "host", "content-length", "content-type", "user-agent"}):
            raise ValueError("LLM_SESSION_HEADER must be an optional non-reserved HTTP header name.")
        self.core = self.prefix + "-core"
        self.bridge = self.prefix + "-bridge"
        self.internal = self.prefix + "-internal"
        self.edge = self.prefix + "-edge"
        self.core_image = "localhost/" + self.prefix + "-core:" + HERMES_REVISION[:12]
        self.bridge_image = "localhost/" + self.prefix + "-bridge:v1"

    def validate(self):
        for name, value in [("LLM_MODEL", self.model), ("LLM_API_KEY", self.provider_key),
                            ("LLM_BASE_URL", self.provider_url), ("NASA_BACKEND_URL", self.backend_url)]:
            if not value or "\n" in value or "\r" in value:
                raise ValueError("Set " + name + " in agent/.env or the operator environment.")
        self.provider_url = base_url(self.provider_url, "LLM_BASE_URL")
        self.backend_url = base_url(self.backend_url, "NASA_BACKEND_URL")
        return self
