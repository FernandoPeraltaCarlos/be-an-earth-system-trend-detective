"""Manage a dedicated public-agent instance using rootless Podman."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess

from settings import CODE, Settings

ROOT = Settings().home
DEFAULT_CAPS = {"CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_FOWNER", "CAP_FSETID", "CAP_KILL",
                "CAP_NET_BIND_SERVICE", "CAP_SETFCAP", "CAP_SETGID", "CAP_SETPCAP",
                "CAP_SETUID", "CAP_SYS_CHROOT"}


def run(*args, check=True):
    return subprocess.run(["podman", *args], check=check, capture_output=True, text=True)


def require_rootless(uid, info):
    if uid == 0 or info.get("host", {}).get("security", {}).get("rootless") is not True:
        raise RuntimeError("Use the normal user with rootless Podman.")


def preflight():
    require_rootless(os.getuid(), json.loads(run("info", "--format", "json").stdout))


def exists(kind, name):
    return run(kind, "exists", name, check=False).returncode == 0


def private_write(path, text):
    if path.is_symlink():
        raise RuntimeError("Refusing to overwrite a symbolic link in instance configuration.")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(text)


def initialize(config=None):
    config = (config or Settings()).validate()
    home = config.home
    home.mkdir(parents=True, exist_ok=True)
    for name, mode in [("secrets", 0o700), ("state", 0o700), ("run", 0o755)]:
        directory = home / name
        if directory.is_symlink():
            raise RuntimeError("Refusing to use a symbolic-link runtime directory.")
        directory.mkdir(mode=mode, exist_ok=True)
        directory.chmod(mode)
    token_file = home / "secrets/tokens.json"
    if token_file.is_symlink():
        raise RuntimeError("Refusing to read a symbolic-link token file.")
    if token_file.exists():
        tokens = json.loads(token_file.read_text())
        if (set(tokens) != {"internal", "core", "client"}
                or any(not isinstance(value, str) or len(value) < 32 or "\n" in value for value in tokens.values())
                or len(set(tokens.values())) != 3):
            raise RuntimeError("Existing instance tokens are invalid.")
    else:
        tokens = {name: secrets.token_hex(32) for name in ["internal", "core", "client"]}
    private_write(token_file, json.dumps(tokens) + "\n")
    rendered = (CODE / "config.example.yaml").read_text()
    for placeholder, value in {
        "__MODEL__": config.model,
        "__BRIDGE_MODEL_URL__": f"http://{config.bridge}:8080/llm/v1",
        "__BRIDGE_URL__": f"http://{config.bridge}:8080",
        "__INTERNAL_TOKEN__": tokens["internal"],
    }.items():
        rendered = rendered.replace(placeholder, json.dumps(value))
    private_write(home / "config.yaml", rendered)
    if home != CODE:
        private_write(home / "SOUL.md", (CODE / "SOUL.md").read_text())
    files = {
        "bridge.env": {
            "INTERNAL_TOKEN": tokens["internal"], "CORE_TOKEN": tokens["core"],
            "CLIENT_TOKEN": tokens["client"], "LLM_API_KEY": config.provider_key,
            "LLM_BASE_URL": config.provider_url, "LLM_MODEL": config.model,
            "NASA_BACKEND_URL": config.backend_url, "CORE_URL": f"http://{config.core}:8642",
            "LLM_SESSION_HEADER": config.session_header,
        },
        "core.env": {
            "OPENAI_API_KEY": tokens["internal"], "API_SERVER_KEY": tokens["core"],
            "API_SERVER_ENABLED": "true", "API_SERVER_HOST": "0.0.0.0", "API_SERVER_PORT": "8642",
            "HERMES_MAX_ITERATIONS": "6", "HERMES_HOME": "/state",
            "HERMES_WRITE_SAFE_ROOT": "/state", "HERMES_DISABLE_UPDATES": "1",
            "EARTH_AGENT_BRIDGE_URL": f"http://{config.bridge}:8080",
        },
        "client.env": {"EARTH_AGENT_API_KEY": tokens["client"],
                       "EARTH_AGENT_URL": f"http://127.0.0.1:{config.port}/v1"},
    }
    for name, values in files.items():
        if any("\n" in value or "\r" in value for value in values.values()):
            raise ValueError("Environment values must fit on one line.")
        private_write(home / "secrets" / name, "".join(f"{key}={value}\n" for key, value in values.items()))
    env_file = home / ".env"
    if env_file.exists() and not env_file.is_symlink():
        env_file.chmod(0o600)
    print("Instance configuration generated. Tokens remain in the private secrets directory.")
    return config


def validate_container(info, name, config=None):
    config = config or Settings()
    if name not in {config.core, config.bridge}:
        raise RuntimeError("Container does not belong to this instance.")
    host, settings = info.get("HostConfig", {}), info.get("Config", {})
    networks = set(info.get("NetworkSettings", {}).get("Networks", {}))
    expected_networks = {config.internal} if name == config.core else {config.internal, config.edge}
    caps = [str(value).upper() for value in host.get("CapDrop", [])]
    dropped = "ALL" in caps or DEFAULT_CAPS.issubset(caps)
    no_caps = (dropped and not host.get("CapAdd") and all(
        key in info and info[key] in (None, []) for key in ("EffectiveCaps", "BoundingCaps")))
    if (not host.get("ReadonlyRootfs") or host.get("Privileged") or not no_caps
            or settings.get("User") != f"{os.getuid()}:{os.getgid()}" or networks != expected_networks
            or "no-new-privileges" not in host.get("SecurityOpt", [])):
        raise RuntimeError("Existing container isolation does not match this instance: " + name)
    expected = {"/state": (config.home / "state", True),
                "/state/config.yaml": (config.home / "config.yaml", False),
                "/state/SOUL.md": (config.home / "SOUL.md", False)} if name == config.core else {
        "/opt/earth-agent/operations.json": (CODE / "operations.json", False),
        "/run/earth-agent": (config.home / "run", True)}
    mounts = {row["Destination"]: row for row in info.get("Mounts", [])}
    if set(mounts) != set(expected):
        raise RuntimeError("Unexpected host mount on " + name)
    for destination, (source, writable) in expected.items():
        row = mounts[destination]
        if Path(row["Source"]).resolve() != source.resolve() or bool(row.get("RW")) != writable:
            raise RuntimeError("Unexpected mount permissions on " + name)
    ports = host.get("PortBindings") or {}
    if name == config.core and ports:
        raise RuntimeError("The model core must not publish ports.")
    if name == config.bridge:
        bindings = ports.get("8080/tcp", [])
        if set(ports) != {"8080/tcp"} or not bindings or any(
                row.get("HostIp") != "127.0.0.1" or row.get("HostPort") != str(config.port) for row in bindings):
            raise RuntimeError("Bridge ingress must use this instance's loopback port.")


def checked_existing(config):
    for name in [config.core, config.bridge]:
        if exists("container", name):
            validate_container(json.loads(run("inspect", name).stdout)[0], name, config)


def build():
    config = Settings()
    preflight()
    for filename, tag in [("Containerfile.bridge", config.bridge_image), ("Containerfile.hermes", config.core_image)]:
        print("Building " + filename + " (dependencies may take several minutes)...", flush=True)
        result = subprocess.run(["podman", "build", "-f", str(CODE / filename), "-t", tag, str(CODE)])
        if result.returncode:
            raise RuntimeError("Image build failed: " + filename)


def up():
    config = Settings().validate()
    preflight()
    checked_existing(config)
    for name in ["config.yaml", "secrets/core.env", "secrets/bridge.env"]:
        if not (config.home / name).is_file():
            raise RuntimeError("Run agentctl.py init before starting this instance.")
    for name, internal in [(config.internal, True), (config.edge, False)]:
        if not exists("network", name):
            run("network", "create", *(["--internal"] if internal else []), name)
        if bool(json.loads(run("network", "inspect", name).stdout)[0].get("internal")) != internal:
            raise RuntimeError("Unexpected network policy: " + name)
    common = ["--restart=unless-stopped", "--read-only", "--cap-drop=all",
              "--security-opt=no-new-privileges", "--pids-limit=128", "--userns=keep-id",
              "--user", f"{os.getuid()}:{os.getgid()}",
              "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=128m",
              "--log-driver=k8s-file", "--log-opt=max-size=8mb"]
    if not exists("container", config.bridge):
        run("create", "--name", config.bridge, *common, "--network", config.edge,
            "--network", config.internal, "--memory=256m", "--cpus=0.5",
            "-p", f"127.0.0.1:{config.port}:8080", "--env-file", str(config.home / "secrets/bridge.env"),
            "--env", "BRIDGE_UNIX_SOCKET=/run/earth-agent/agent.sock",
            "-v", f"{CODE}/operations.json:/opt/earth-agent/operations.json:ro",
            "-v", f"{config.home}/run:/run/earth-agent:rw", config.bridge_image)
    if not exists("container", config.core):
        run("create", "--name", config.core, *common, "--network", config.internal,
            "--memory=1536m", "--cpus=1.25", "--hostname", config.core,
            "--env-file", str(config.home / "secrets/core.env"),
            "-v", f"{config.home}/state:/state:rw", "-v", f"{config.home}/config.yaml:/state/config.yaml:ro",
            "-v", f"{config.home}/SOUL.md:/state/SOUL.md:ro", config.core_image)
    for name, image in [(config.bridge, config.bridge_image), (config.core, config.core_image)]:
        info = json.loads(run("inspect", name).stdout)[0]
        validate_container(info, name, config)
        expected = json.loads(run("image", "inspect", image).stdout)[0]["Id"].removeprefix("sha256:")
        if info["Image"].removeprefix("sha256:") != expected:
            raise RuntimeError("Image changed; run restart to recreate only this instance.")
    run("start", config.bridge)
    run("start", config.core)
    print(f"Started {config.prefix}. Authenticated ingress: http://127.0.0.1:{config.port}")


def down():
    config = Settings()
    preflight()
    checked_existing(config)
    for name in [config.core, config.bridge]:
        if exists("container", name):
            run("stop", "--time=20", name)
    print("Stopped only this instance; private state retained.")


def restart():
    config = Settings()
    down()
    for name in [config.core, config.bridge]:
        if exists("container", name):
            run("rm", name)
    initialize(config)
    up()


def status():
    config = Settings()
    preflight()
    for name in [config.core, config.bridge]:
        result = run("container", "inspect", "--format", "{{.Name}} {{.State.Status}}", name, check=False)
        print(result.stdout.strip() if result.returncode == 0 else name + " not created")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "build", "up", "down", "restart", "status"])
    args = parser.parse_args()
    try:
        if args.action == "init":
            initialize()
        else:
            globals()[args.action]()
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError):
        # Do not print subprocess arguments, generated config or secret-bearing provider errors.
        print("Agent operation failed. Check configuration, instance ownership and rootless Podman.")
        raise SystemExit(1)
