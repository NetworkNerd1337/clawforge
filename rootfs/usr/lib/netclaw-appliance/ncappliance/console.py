"""The screen on the appliance: setup, status and approvals. It is not a shell.

This is the one place where a person is known to be present, so everything the
agent may only ask for is decided here.
"""
import getpass
import hashlib
import json
import os
import pwd
import signal
import ssl
import subprocess
import time

from . import broker, health, secrets, setup, slots, update, wipe
from .common import (AUDIT, GATEWAY_PORT, HOME, RUN, SEED, ApplianceError, audit, image_info, read_json, run,
                     verify_audit, write_json)


class Cancelled(Exception):
    pass


def ask(prompt, default="", hidden=False):
    suffix = f" [{default}]" if default else ""
    try:
        if hidden:
            answer = getpass.getpass(f"{prompt}{suffix}: ").strip()
        else:
            # input(prompt) writes the prompt to stderr, which goes to the log and not to the screen.
            print(f"{prompt}{suffix}: ", end="", flush=True)
            answer = input().strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise Cancelled from None
    # Show nothing unprintable: terminal escapes could disguise what is approved.
    return answer or default


def printable(text):
    return "".join(c if c.isprintable() else "?" for c in str(text))[:200]


def confirm(word, prompt):
    return ask(f"{prompt} Type {word} to confirm") == word


def addresses():
    found = []
    for link in json.loads(run("ip", "-json", "addr", "show", "scope", "global", check=False).stdout or b"[]"):
        found += [item["local"] for item in link.get("addr_info", []) if item.get("family") == "inet"]
    return found


def openclaw(*args):
    """Run the OpenClaw client as the agent's user, never as root."""
    identity = pwd.getpwnam("netclaw")
    environment = {
        "HOME": HOME, "USER": "netclaw", "PATH": "/opt/node/bin:/usr/bin:/bin", "NO_COLOR": "1",
        "OPENCLAW_NIX_MODE": "1", "OPENCLAW_STATE_DIR": f"{HOME}/.openclaw",
        "OPENCLAW_CONFIG_PATH": "/run/netclaw/service/openclaw.json",
        "NODE_EXTRA_CA_CERTS": "/run/netclaw/service/tls.crt",
        "OPENCLAW_GATEWAY_TOKEN": secrets.load()["gateway_token"]}
    result = subprocess.run([str(SEED / ".local/bin/openclaw"), *args], env=environment, cwd="/", timeout=240,
                            user=identity.pw_uid, group=identity.pw_gid, extra_groups=[], capture_output=True)
    if result.returncode:
        raise ApplianceError(printable(result.stderr.decode(errors="replace").strip()[-200:]))
    return result.stdout


def status():
    info = image_info()
    print(f"\n  NetClaw appliance  version {info['version']}  NetClaw {info['netclaw_commit'][:12]}")
    if not setup.configured():
        print("  Not set up yet.")
        return
    settings = read_json(setup.SETTINGS)
    ready = health.active("netclaw.service") and health.gateway_ready()
    state = "ready" if ready else run("systemctl", "is-active", "netclaw.service", check=False).stdout.decode().strip()
    print(f"  Agent: {state}   Profile: {settings['profile']}   Provider: {settings['provider']}")
    for address in addresses() or ["(no network address yet)"]:
        print(f"  Open: https://{address}:{GATEWAY_PORT}/")
    try:
        der = ssl.PEM_cert_to_DER_cert((RUN / "service/tls.crt").read_text())
        print("  Certificate SHA-256: " + ":".join(f"{b:02X}" for b in hashlib.sha256(der).digest()))
    except OSError:
        pass
    for path, what in ((update.PENDING, "version"), (broker.PROFILE_PENDING, "profile")):
        pending = read_json(path, {})
        if pending:
            print(f"  WAITING FOR APPROVAL: {what} {printable(pending[what])}")


def wizard():
    print("\nSetup. Press Ctrl+C to go back.\n")
    names = list(setup.PROVIDERS)
    for number, name in enumerate(names, 1):
        print(f"  {number}. {name}")
    choice = ask("Model provider", "1")
    if not choice.isdigit() or not 1 <= int(choice) <= len(names):
        raise ApplianceError("no such provider")
    raw = {"provider": names[int(choice) - 1]}
    variable, model = setup.PROVIDERS[raw["provider"]]
    if raw["provider"] == "custom":
        raw["base_url"] = ask("OpenAI-compatible base URL")
    if raw["provider"] != "local":
        raw["model"] = ask("Model", model or "custom/")
    if variable:
        raw["api_key"] = ask("API key (not shown)", hidden=True)
    raw["profile"] = ask("Profile (" + ", ".join(setup.profiles()) + ")", "minimal")
    raw["hostname"] = ask("Host name", "netclaw")
    ssid = ask("Wi-Fi name (empty for cable)")
    if ssid:
        raw["wifi"] = {"ssid": ssid, "psk": ask("Wi-Fi password (not shown)", hidden=True),
                       "country": ask("Wi-Fi country code", "US").upper()}
    if raw["provider"] != "local" and ask("Add the small local model for short internal jobs? y/n", "n").lower() == "y":
        raw["local_model"] = "qwen3-4b"
    setup.apply_settings(raw, "console")
    print("Saved.")
    restart()


def restart():
    print("Starting the agent. This can take a few minutes.")
    run("systemctl", "reset-failed", "netclaw-prepare.service", "netclaw.service", check=False)
    run("systemctl", "restart", "netclaw-prepare.service")
    run("systemctl", "--no-block", "restart", "netclaw.service")


def show_token():
    if confirm("SHOW", "This displays the access token on the screen."):
        print(f"\n  Access token: {secrets.load()['gateway_token']}\n")
        audit("token.show", "allow")
        ask("Press Enter to clear the screen")
        print("\033[2J\033[H", end="")


def pair():
    print("Asking the agent. This can take a moment.")
    pending = json.loads(openclaw("devices", "list", "--json")).get("pending", [])
    if not pending:
        print("No browser is waiting. Open the address above in a browser and enter the token first.")
        return
    for number, item in enumerate(pending, 1):
        print(f"  {number}. {printable(item.get('remoteIp', 'unknown address'))}  "
              f"{printable(item.get('displayName') or item.get('platform') or 'browser')}  "
              f"id {printable(item.get('deviceId', ''))[:16]}")
    choice = ask("Approve which one (empty for none)")
    if choice.isdigit() and 1 <= int(choice) <= len(pending):
        item = pending[int(choice) - 1]
        openclaw("devices", "approve", item["requestId"])
        audit("device.pair", "allow", device=printable(item.get("deviceId", ""))[:64])
        print("Approved.")


def approve_update():
    pending = read_json(update.PENDING, {})
    if pending:
        source = pending["source"]
    elif ask("Nothing was requested. Check the update source now? y/n", "y").lower() == "y":
        source = read_json(setup.SETTINGS).get("update_url")
        if not source:
            raise ApplianceError("no update source is configured; use a USB stick instead")
    else:
        return
    offer(source)


def offer(source):
    manifest = update.check(source)
    print(f"  Running: {image_info()['version']}   Offered: {manifest['version']}   Signed by: {manifest['_key']}")
    older = not update.newer(manifest)
    if older:
        print("  WARNING: this is not newer. Older versions can have known security holes.")
    if not confirm("DOWNGRADE" if older else "UPDATE", "The appliance will restart."):
        return
    audit("update.approve", "allow", version=manifest["version"], downgrade=older)
    print("Writing and checking the other slot. This takes several minutes.")
    slot = update.install(source, manifest, allow_downgrade=older)
    print("Restarting into the new version. If it does not work, the old one comes back.")
    slots.trial_reboot(slot)
    time.sleep(120)


def approve_profile():
    pending = read_json(broker.PROFILE_PENDING, {})
    name = ask("Profile (" + ", ".join(setup.profiles()) + ")", pending.get("profile", ""))
    if name not in setup.profiles():
        raise ApplianceError("no such profile")
    if confirm("APPLY", f"Switch to profile {name}?"):
        settings = read_json(setup.SETTINGS)
        settings["profile"] = name
        write_json(setup.SETTINGS, settings)
        broker.PROFILE_PENDING.unlink(missing_ok=True)
        audit("profile.approve", "allow", profile=name)
        restart()


def show_audit():
    print(f"  {verify_audit()} records, chain intact. Most recent:")
    for line in AUDIT.read_text().splitlines()[-12:]:
        record = json.loads(line)
        print("  " + printable(f"{record['time']} {record['event']} {record['decision']} "
                               f"{record.get('skill') or record.get('version') or ''} {record.get('reason', '')}"))


def power():
    choice = ask("r to restart, o to power off")
    if choice in ("r", "o"):
        run("systemctl", "reboot" if choice == "r" else "poweroff")
        time.sleep(60)


def wipe_all():
    print("  This destroys all keys, settings, history and credentials. It cannot be undone.")
    if confirm("ZEROIZE", "Wipe this appliance?"):
        audit("zeroize", "allow", origin="console")
        wipe.zeroize()


MENU = [("Show access token", show_token), ("Approve a browser", pair), ("Update", approve_update),
        ("Update from USB stick", lambda: update.usb_source(offer)), ("Change profile", approve_profile),
        ("Change model provider and settings", wizard), ("Audit log", show_audit), ("Restart or power off", power),
        ("Wipe this appliance", wipe_all)]


def main():
    signal.signal(signal.SIGTSTP, signal.SIG_IGN)
    signal.signal(signal.SIGQUIT, signal.SIG_IGN)
    os.umask(0o077)
    print("\033[2J\033[H", end="")
    while True:
        try:
            status()
            if not setup.configured():
                ask("\nPress Enter to start setup")
                wizard()
                continue
            print()
            for number, (title, _) in enumerate(MENU, 1):
                print(f"  {number}. {title}")
            choice = ask("\nChoose (Enter to refresh)")
            if choice.isdigit() and 1 <= int(choice) <= len(MENU):
                MENU[int(choice) - 1][1]()
        except Cancelled:
            time.sleep(0.5)
        except (ApplianceError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            print(f"  Not done: {printable(error)}")
