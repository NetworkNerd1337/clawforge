"""Recovery login on the serial port. Only runs with netclaw.recovery=1."""
import getpass
import hashlib
import hmac
import os
import time

from .common import ETC, audit


def hash_passphrase(passphrase, salt=None):
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(passphrase.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024)
    return f"scrypt${salt.hex()}${digest.hex()}"


def matches(passphrase, stored):
    _, salt, _ = stored.strip().split("$")
    return hmac.compare_digest(hash_passphrase(passphrase, bytes.fromhex(salt)), stored.strip())


def login():
    stored = (ETC / "recovery.hash").read_text()
    print("\nNetClaw appliance recovery\nThe agent is not running. All access is logged.\n", flush=True)
    while True:
        try:
            passphrase = getpass.getpass("Recovery passphrase: ")
        except EOFError:
            time.sleep(1)
            continue
        if passphrase and matches(passphrase, stored):
            audit("recovery.login", "allow")
            os.execv("/bin/bash", ["-bash"])
        audit("recovery.login", "deny")
        time.sleep(3)
