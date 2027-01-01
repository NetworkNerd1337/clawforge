"""Encrypted store for provider keys, device credentials and the gateway token.

systemd-creds encrypts the store with the host key in /var/lib/systemd. That key
is on the same disk, because a Pi 5 has no TPM: a stolen SD card is not protected.
What it does give is a fast wipe: destroying the one key destroys every secret.
"""
import json

from .common import STATE, ApplianceError, run, write_atomic

STORE = STATE / "secrets.cred"
NAME = "netclaw-secrets"


def load():
    if not STORE.exists():
        return {}
    result = run("systemd-creds", "decrypt", f"--name={NAME}", STORE, "-")
    return json.loads(result.stdout)


def save(value):
    result = run("systemd-creds", "encrypt", "--with-key=host", f"--name={NAME}", "-", "-",
                 input=json.dumps(value).encode())
    if not result.stdout:
        raise ApplianceError("encryption produced no output")
    write_atomic(STORE, result.stdout, 0o600)
