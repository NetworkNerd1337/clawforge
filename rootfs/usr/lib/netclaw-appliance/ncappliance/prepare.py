"""Turn settings, a profile and verified skills into what netclaw.service runs with.

Runs as root before the agent. Everything the agent must not change is written
under /run/netclaw by root and bind-mounted read-only into the service.
"""
import grp
import os
import pwd
import re
import shutil
from pathlib import Path

from . import catalog, secrets, setup, skills, wipe
from .common import (GATEWAY_PORT, HOME, LOCAL_MODEL_PORT, NETCLAW, RUN, SEED, ApplianceError, audit, log,
                     read_json, run, safe_name, write_atomic, write_json)

USER = "netclaw"
DROPIN = Path("/run/systemd/system/netclaw.service.d/50-appliance.conf")
# Skill folders OpenClaw also searches. They are covered by an empty read-only mount.
EXTRA_SKILL_ROOTS = (".agents", ".openclaw/skills", ".openclaw/extensions", ".openclaw/workspace/.agents",
                     ".openclaw/workspace/.openclaw/extensions")
# A mount point cannot be renamed, but its parent can. Without these self-binds the
# agent could move its workspace aside and put an unsigned skills folder in its place.
ANCHORS = ("", ".openclaw", ".openclaw/workspace", ".openclaw/workspace/.openclaw", ".openclaw/workspace/testbed")
# Sections a profile may add to openclaw.json. Security-relevant ones are not listed.
PROFILE_SECTIONS = {"channels", "messages", "session", "cron"}


def load_profile(name):
    profile = read_json(NETCLAW / "profiles" / f"{safe_name(name, 'profile')}.json")
    unknown = set(profile) - {"name", "description", "components", "skills", "mcp_servers", "remote_mcp", "capabilities",
                              "bundled_skills", "system_packages", "openclaw"}
    if unknown or profile.get("name") != name:
        raise ApplianceError(f"profile {name} is malformed: {sorted(unknown) or 'name does not match file'}")
    if profile["skills"] != "*":
        for skill in profile["skills"]:
            safe_name(skill, "skill name")
    if set(profile["capabilities"]) - skills.CAPABILITIES:
        raise ApplianceError(f"profile {name} allows an unknown capability")
    if set(profile.get("openclaw", {})) - PROFILE_SECTIONS:
        raise ApplianceError(f"profile {name} sets a protected OpenClaw section")
    return profile


def openclaw_config(settings, profile, capabilities, seed, limits, models):
    """Build the complete, immutable gateway configuration."""
    available = seed.get("mcp", {}).get("servers", {})
    servers = {}
    for name in profile["mcp_servers"]:
        if name in available:
            servers[name] = available[name]
        else:
            log(f"profile asks for MCP server {name}, which this image does not contain")
    for name, entry in profile.get("remote_mcp", {}).items():
        if set(entry) - {"url", "headers", "transport"} or not str(entry.get("url", "")).startswith("https://"):
            raise ApplianceError(f"remote MCP server {name} must be an https URL")
        servers[name] = entry

    providers = {}
    if settings["provider"] == "custom":
        providers["custom"] = {
            "baseUrl": settings["base_url"], "apiKey": "${NETCLAW_CUSTOM_API_KEY}", "api": "openai-completions",
            "models": [model_entry(settings["model"].split("/", 1)[1], 131072, 8192)]}
    local = settings.get("local_model")
    defaults = {"workspace": f"{HOME}/.openclaw/workspace"}
    if local:
        providers["local"] = {
            "baseUrl": f"http://127.0.0.1:{LOCAL_MODEL_PORT}/v1", "apiKey": "local", "api": "openai-completions",
            "models": [model_entry(local, models[local]["context"], 2048)]}
        # The small model takes titles and other short internal jobs. It is not a
        # fallback for the main model, which must not be replaced by it silently.
        defaults["utilityModel"] = f"local/{local}"
    defaults["model"] = {"primary": f"local/{local}" if settings["provider"] == "local" else settings["model"]}

    denied = ["gateway"]
    if "exec" not in capabilities:
        denied.append("group:runtime")
    config = dict(profile.get("openclaw", {}))
    config.update({
        "gateway": {
            "mode": "local", "bind": "lan", "port": GATEWAY_PORT,
            "auth": {"mode": "token", "token": {"source": "env", "provider": "default", "id": "OPENCLAW_GATEWAY_TOKEN"}},
            "tls": {"enabled": True, "certPath": "/run/netclaw/service/tls.crt", "keyPath": "/run/netclaw/service/tls.key"},
            # OpenClaw itself accepts a private IP address that the browser connected to.
            # Never add localhost: OpenClaw then treats anyone who sends that name as local
            # and skips the approval on the screen.
            "controlUi": {"allowedOrigins": [f"https://{name}:{GATEWAY_PORT}" for name in (
                settings["hostname"], f"{settings['hostname']}.local")]},
            "reload": {"mode": "off"},
        },
        "agents": {"defaults": defaults},
        "mcp": {"servers": servers},
        "skills": {"allowBundled": profile.get("bundled_skills") or ["none"], "limits": limits,
                   "load": {"watch": False}, "workshop": {"autonomous": {"enabled": False}}},
        "tools": {"deny": denied},
        "commands": {"restart": False},
        "discovery": {"mdns": {"mode": "off"}},
        "update": {"checkOnStart": False},
    })
    if providers:
        config["models"] = {"mode": "merge", "providers": providers}
    return config


def model_entry(identifier, context, output):
    return {"id": identifier, "name": identifier, "reasoning": False, "input": ["text"],
            "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
            "contextWindow": context, "maxTokens": output}


def dotenv(values):
    """Merge NetClaw's own paths with the decrypted secrets."""
    lines = []
    for name, value in values.items():
        quoted = value if re.fullmatch(r"[A-Za-z0-9_@%+=:,./-]*", value) else "'" + value + "'"
        if "'" in value:
            raise ApplianceError(f"{name} holds a single quote, which the dotenv format cannot carry")
        lines.append(f"{name}={quoted}")
    return "\n".join(lines) + "\n"


def seed_env():
    values = {}
    for line in (SEED / ".openclaw/.env").read_text().splitlines():
        name, mark, value = line.partition("=")
        if mark and re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
            values[name] = value.strip("'\"")
    return values


def immutable_paths():
    """Installed code under the home directory, as paths relative to it."""
    found = [".local"]
    for path in sorted((SEED / ".openclaw").iterdir()):
        if path.name == "python-runtimes" or re.fullmatch(r"\.[a-z]+-venv-generation-\w+", path.name):
            found.append(f".openclaw/{path.name}")
    return found


def prepare_home(identity, binds):
    """Create the persistent home and the mount points inside it.

    The agent owns this tree and could have planted links, so the work is done
    with the agent's own rights, never as root.
    """
    script = r'''
set -eu
cd "$1"; shift
seed=$1; shift
mkdir -p .openclaw/workspace
chmod 700 .openclaw
for name in AGENTS.md HEARTBEAT.md IDENTITY.md SOUL.md TOOLS.md USER.md; do
  [ ! -f "$seed/.openclaw/workspace/$name" ] || [ -e ".openclaw/workspace/$name" ] || cp "$seed/.openclaw/workspace/$name" .openclaw/workspace/
done
for link in "$seed"/.openclaw/*-venv; do
  [ -L "$link" ] || continue
  target=".openclaw/$(basename "$link")"
  rm -rf "$target"
  cp -P "$link" "$target"
done
for path in "$@"; do
  if [ -L "$path" ] || { [ -e "$path" ] && [ ! -d "$path" ]; }; then rm -f "$path"; fi
  mkdir -p "$path"
done
for file in .openclaw/.env .openclaw/workspace/testbed/testbed.yaml; do
  mkdir -p "$(dirname "$file")"
  [ -f "$file" ] && [ ! -L "$file" ] || { rm -rf "$file"; : > "$file"; }
done
'''
    run("setpriv", f"--reuid={identity.pw_uid}", f"--regid={identity.pw_gid}", "--clear-groups", "--no-new-privs",
        "sh", "-c", script, "prepare-home", HOME, SEED, *binds)


def service_dropin(capabilities, immutable):
    lines = ["[Service]"]
    for path in ANCHORS:
        full = f"{HOME}/{path}".rstrip("/")
        lines.append(f"BindPaths={full}:{full}")
    for path in immutable:
        lines.append(f"BindReadOnlyPaths={SEED}/{path}:{HOME}/{path}")
    lines.append(f"BindReadOnlyPaths=/run/netclaw/skills:{HOME}/.openclaw/workspace/skills")
    for path in EXTRA_SKILL_ROOTS:
        lines.append(f"BindReadOnlyPaths=/run/netclaw/empty:{HOME}/{path}")
    lines.append(f"BindReadOnlyPaths=/run/netclaw/service/dotenv:{HOME}/.openclaw/.env")
    lines.append(f"BindReadOnlyPaths=/run/netclaw/service/testbed.yaml:{HOME}/.openclaw/workspace/testbed/testbed.yaml")
    if "net.raw" in capabilities:
        lines += ["CapabilityBoundingSet=CAP_NET_RAW", "AmbientCapabilities=CAP_NET_RAW",
                  "RestrictAddressFamilies=AF_PACKET"]
    if "device.serial" in capabilities:
        lines += ["PrivateDevices=no", "DevicePolicy=closed", "DeviceAllow=char-ttyUSB rw", "DeviceAllow=char-ttyACM rw",
                  "SupplementaryGroups=dialout"]
    if "appliance.request" in capabilities:
        lines += ["BindPaths=/run/netclaw/requests", "BindReadOnlyPaths=/run/netclaw/status"]
    return "\n".join(lines) + "\n"


def certificate(settings):
    """Create the appliance's own TLS certificate once, and keep the key encrypted."""
    private = secrets.load()
    if private.get("tls_host") != settings["hostname"]:
        work = RUN / "tls-work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(mode=0o700)
        try:
            host = settings["hostname"]
            run("openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                "-keyout", work / "key", "-out", work / "crt", "-days", "3650", "-subj", f"/CN={host}",
                "-addext", f"subjectAltName=DNS:{host},DNS:{host}.local,DNS:localhost,IP:127.0.0.1")
            private.update(tls_host=host, tls_key=(work / "key").read_text(), tls_crt=(work / "crt").read_text())
            secrets.save(private)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return private


def missing_packages(profile):
    return [name for name in profile.get("system_packages", [])
            if run("dpkg-query", "-W", "-f=${Status}", name, check=False).stdout != b"install ok installed"]


def prepare():
    for name, mode in (("", 0o755), ("empty", 0o755), ("status", 0o755), ("service", 0o750)):
        (RUN / name).mkdir(parents=True, exist_ok=True)
        os.chmod(RUN / name, mode)
    identity = pwd.getpwnam(USER)
    group = grp.getgrnam(USER).gr_gid
    os.chown(RUN / "service", 0, group)
    requests = RUN / "requests"
    requests.mkdir(exist_ok=True)
    os.chown(requests, 0, group)
    os.chmod(requests, 0o1730)
    try:
        if setup.config_partition(wipe.requested):
            wipe.zeroize()
            return
        if not setup.configured():
            setup.config_partition(setup.import_file)
    except ApplianceError as error:
        log(f"CONFIG partition: {error}")
    if not setup.configured():
        raise ApplianceError("the appliance is not set up yet")

    settings = read_json(setup.SETTINGS)
    profile = load_profile(settings["profile"])
    absent = missing_packages(profile)
    if absent:
        audit("profile.apply", "deny", profile=profile["name"], reason="packages not in this image: " + ",".join(absent))
        raise ApplianceError("this image was built without packages the profile needs: " + ", ".join(absent))
    private = certificate(settings)
    setup.write_network(settings, private)
    run("networkctl", "reload", check=False)
    if settings.get("wifi"):
        run("systemctl", "--no-block", "start", "netclaw-wifi.service", check=False)
    run("hostnamectl", "--transient", "set-hostname", settings["hostname"], check=False)
    zone = Path("/usr/share/zoneinfo") / settings["timezone"]
    if zone.is_file():
        Path("/etc/localtime").unlink(missing_ok=True)
        Path("/etc/localtime").symlink_to(zone)

    if profile["skills"] != "*" and settings.get("catalog_url"):
        catalog.fetch_missing(settings["catalog_url"], profile["skills"])
    admitted = skills.admit(profile)
    capabilities = {item for manifest in admitted.values() for item in manifest["capabilities"]}
    config = openclaw_config(settings, profile, capabilities, read_json(SEED / ".openclaw/openclaw.json"),
                             read_json(NETCLAW / "config/skill-limits.json")["limits"], read_json(NETCLAW / "models.json"))

    service = RUN / "service"
    write_json(service / "openclaw.json", config, 0o640, group)
    environment = {**seed_env(), **private["env"], "OPENCLAW_GATEWAY_TOKEN": private["gateway_token"]}
    write_atomic(service / "dotenv", dotenv(environment), 0o640, group)
    write_atomic(service / "testbed.yaml", private.get("testbed") or "devices: {}\n", 0o640, group)
    write_atomic(service / "tls.crt", private["tls_crt"], 0o644, group)
    write_atomic(service / "tls.key", private["tls_key"], 0o640, group)

    immutable = immutable_paths()
    prepare_home(identity, [*(path for path in ANCHORS if path), *immutable, ".openclaw/workspace/skills", *EXTRA_SKILL_ROOTS])
    write_atomic(DROPIN, service_dropin(capabilities, immutable), 0o644)
    wanted = [] if profile["skills"] == "*" else profile["skills"]
    write_json(RUN / "status/profile.json", {
        "profile": profile["name"], "skills": sorted(admitted), "capabilities": sorted(capabilities),
        "missing_skills": sorted(set(wanted) - set(admitted))}, 0o644)
    audit("profile.apply", "allow", profile=profile["name"], skills=len(admitted), capabilities=sorted(capabilities))
    if settings.get("local_model"):
        write_atomic(RUN / "local-model.env", model_environment(settings["local_model"]), 0o644)
        run("systemctl", "--no-block", "start", "netclaw-model.service", check=False)
    # The unit's confinement changed on disk; systemd must read it before the start.
    run("systemctl", "daemon-reload")


def model_environment(name):
    model = read_json(NETCLAW / "models.json")[name]
    return f"MODEL_NAME={name}\nMODEL_FILE=/opt/models/{model['file']}\nMODEL_CONTEXT={model['context']}\n"
