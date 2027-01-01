"""First-boot configuration: validate settings and store them.

Settings come from netclaw-setup.json on the boot medium's CONFIG partition or from
the wizard on the attached screen. Both paths end in apply_settings().
"""
import ipaddress
import os
import re
import secrets as tokens
from pathlib import Path

from . import secrets
from .common import (NETCLAW, RUN, STATE, ApplianceError, audit, log, read_json, run, safe_name,
                     write_atomic, write_json)

SETTINGS = STATE / "settings.json"
SETUP_FILE = "netclaw-setup.json"
# provider: (environment variable for the key, default model)
PROVIDERS = {
    "anthropic": ("ANTHROPIC_API_KEY", "anthropic/claude-sonnet-5"),
    "xai": ("XAI_API_KEY", "xai/grok-4.3"),
    "openai": ("OPENAI_API_KEY", "openai/gpt-5.5"),
    "google": ("GEMINI_API_KEY", "google/gemini-3.1-pro-preview"),
    "openrouter": ("OPENROUTER_API_KEY", "openrouter/auto"),
    "custom": ("NETCLAW_CUSTOM_API_KEY", None),
    "local": (None, None),
}
KNOWN = {"provider", "model", "api_key", "base_url", "hostname", "timezone", "profile", "local_model",
         "wifi", "address", "gateway", "dns", "update_url", "catalog_url", "env", "testbed"}
RESERVED_ENV = re.compile(r"^(OPENCLAW_|NODE_|LD_|PYTHON|PATH$|HOME$|SHELL$|BASH_)")


def _text(raw, key, pattern, required=False):
    value = raw.get(key)
    if value in (None, ""):
        if required:
            raise ApplianceError(f"{key} is required")
        return None
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ApplianceError(f"{key} is not valid")
    return value


def profiles():
    return sorted(path.stem for path in (NETCLAW / "profiles").glob("*.json"))


def validate(raw):
    """Split raw settings into (public settings, secrets). Raises on anything odd."""
    if not isinstance(raw, dict):
        raise ApplianceError("the setup file must hold one JSON object")
    unknown = {key for key in raw if not key.startswith("_")} - KNOWN
    if unknown:
        raise ApplianceError("unknown settings: " + ", ".join(sorted(unknown)))
    provider = raw.get("provider")
    if provider not in PROVIDERS:
        raise ApplianceError("provider must be one of: " + ", ".join(PROVIDERS))
    variable, default_model = PROVIDERS[provider]
    url = r"https?://[A-Za-z0-9.\[\]:_-]+(/[A-Za-z0-9._~/-]*)?"
    settings = {
        "provider": provider,
        "model": _text(raw, "model", r"[A-Za-z0-9._-]+(/[A-Za-z0-9._:-]+)+") or default_model,
        "base_url": _text(raw, "base_url", url, required=provider == "custom"),
        "hostname": _text(raw, "hostname", r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?") or "netclaw",
        "timezone": _text(raw, "timezone", r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*") or "UTC",
        "profile": safe_name(raw.get("profile") or "minimal", "profile"),
        "local_model": raw.get("local_model") or ("qwen3-4b" if provider == "local" else None),
        "update_url": _text(raw, "update_url", url),
        "catalog_url": _text(raw, "catalog_url", url),
        "address": None, "gateway": None, "dns": [], "wifi": None,
    }
    if settings["hostname"] == "localhost":
        raise ApplianceError("hostname cannot be localhost")
    if provider == "custom":
        if not settings["model"] or not settings["model"].startswith("custom/"):
            raise ApplianceError("model is required for a custom provider, in the form custom/<model id>")
    if settings["profile"] not in profiles():
        raise ApplianceError("profile must be one of: " + ", ".join(profiles()))
    if settings["local_model"] and settings["local_model"] not in read_json(NETCLAW / "models.json"):
        raise ApplianceError("local_model is not in this image's model list")
    try:
        if raw.get("address"):
            settings["address"] = str(ipaddress.ip_interface(raw["address"]))
            settings["gateway"] = str(ipaddress.ip_address(raw["gateway"])) if raw.get("gateway") else None
        settings["dns"] = [str(ipaddress.ip_address(item)) for item in raw.get("dns") or []]
    except (ValueError, TypeError) as error:
        raise ApplianceError(f"network settings: {error}") from None

    private = {"env": {}}
    if variable:
        key = raw.get("api_key")
        if not isinstance(key, str) or not re.fullmatch(r"[\x21-\x7e]{8,512}", key):
            raise ApplianceError("api_key is missing or malformed")
        private["env"][variable] = key
    for name, value in (raw.get("env") or {}).items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,80}", name) or RESERVED_ENV.match(name):
            raise ApplianceError(f"env name not allowed: {name}")
        if not isinstance(value, str) or re.search(r"[\r\n\0]", value):
            raise ApplianceError(f"env value for {name} must be one line of text")
        private["env"][name] = value
    wifi = raw.get("wifi")
    if wifi:
        if (not isinstance(wifi, dict) or not isinstance(wifi.get("ssid"), str) or not 1 <= len(wifi["ssid"].encode()) <= 32
                or not re.fullmatch(r"[\x20-\x7e]{8,63}", str(wifi.get("psk", "")))
                or not re.fullmatch(r"[A-Z]{2}", str(wifi.get("country", "")))):
            raise ApplianceError("wifi needs ssid, psk (8 to 63 characters) and a two-letter country")
        settings["wifi"] = {"ssid": wifi["ssid"], "country": wifi["country"]}
        private["wifi_psk"] = wifi["psk"]
    testbed = raw.get("testbed")
    if testbed is not None:
        if not isinstance(testbed, str) or len(testbed) > 1024 * 1024:
            raise ApplianceError("testbed must be the text of a pyATS testbed file")
        private["testbed"] = testbed
    return settings, private


def new_token():
    """A token that a person types from one screen into another: no letters that look alike."""
    letters = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(tokens.choice(letters) for _ in range(5)) for _ in range(6))


def apply_settings(raw, origin):
    settings, private = validate(raw)
    try:
        previous = secrets.load()
    except ApplianceError:
        previous = {}
    private["gateway_token"] = previous.get("gateway_token") or new_token()
    if "testbed" not in private and "testbed" in previous:
        private["testbed"] = previous["testbed"]
    secrets.save(private)
    write_json(SETTINGS, settings)
    audit("setup", "applied", origin=origin, provider=settings["provider"], profile=settings["profile"])
    return settings


def config_partition(action):
    """Mount the CONFIG partition privately, run action(path), always unmount."""
    device = Path("/dev/disk/by-partlabel/NC_CONFIG")
    if not device.exists():
        raise ApplianceError("the CONFIG partition is missing")
    point = RUN / "config"
    point.mkdir(parents=True, exist_ok=True)
    run("mount", "-t", "vfat", "-o", "umask=0077,nodev,nosuid,noexec,sync", device, point)
    try:
        return action(point)
    finally:
        run("umount", point)


def import_file(directory):
    """Use the setup file if there is one, then remove the secrets it holds."""
    path = Path(directory) / SETUP_FILE
    if not path.exists():
        return False
    result = Path(directory) / "netclaw-setup-result.txt"
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ApplianceError("the setup file is too large")
        try:
            raw = read_json(path)
        except ValueError as error:
            raise ApplianceError(f"the setup file is not valid JSON: {error}") from None
        apply_settings(raw, "file")
    except ApplianceError as error:
        # Leave the file for the owner to correct. The message never holds a value.
        result.write_text(f"Setup was not applied: {error}\n")
        log(f"setup file rejected: {error}")
        return False
    with open(path, "r+b") as stream:
        stream.write(b"\0" * os.path.getsize(path))
        stream.flush()
        os.fsync(stream.fileno())
    path.unlink()
    result.write_text("Setup was applied. The setup file was removed because it held secrets.\n")
    return True


def configured():
    return SETTINGS.exists() and secrets.STORE.exists()



def write_network(settings, private):
    """Render networkd and Wi-Fi configuration into /run."""
    lines = ["[Match]", "Type=ether wlan", "", "[Network]"]
    if settings.get("address"):
        lines += [f"Address={settings['address']}"] + ([f"Gateway={settings['gateway']}"] if settings["gateway"] else [])
    else:
        lines += ["DHCP=yes"]
    lines += [f"DNS={item}" for item in settings.get("dns", [])]
    lines += ["LinkLocalAddressing=ipv6", "MulticastDNS=no", "LLMNR=no", ""]
    write_atomic("/run/systemd/network/10-netclaw.network", "\n".join(lines), 0o644)
    if settings.get("wifi"):
        # Hex SSID and a derived key need no quoting rules.
        import hashlib
        ssid = settings["wifi"]["ssid"].encode()
        psk = hashlib.pbkdf2_hmac("sha1", private["wifi_psk"].encode(), ssid, 4096, 32).hex()
        write_atomic("/run/netclaw/wpa_supplicant.conf",
                     f"country={settings['wifi']['country']}\nnetwork={{\n ssid={ssid.hex()}\n psk={psk}\n}}\n", 0o600)
