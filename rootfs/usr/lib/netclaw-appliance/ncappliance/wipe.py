"""Zeroization: destroy the key first, then everything it protected.

Flash storage remaps blocks, so overwriting a file does not prove the old cells are
gone. Destroying the small host key makes the encrypted secrets unreadable in
practice; the discard of the whole data partition asks the card to drop the rest.
"""
import os
import time
from pathlib import Path

from .common import DATA, STATE, log, run

HOST_KEY = DATA / "system/systemd/credential.secret"
MARKER = "ZEROIZE"


def overwrite(path):
    try:
        size = os.path.getsize(path)
        with open(path, "r+b") as stream:
            for pattern in (os.urandom(size), b"\0" * size):
                stream.seek(0)
                stream.write(pattern)
                stream.flush()
                os.fsync(stream.fileno())
        os.unlink(path)
    except OSError as error:
        log(f"zeroize: {path}: {error}")


def zeroize(reboot=True):
    log("ZEROIZE: destroying keys and state")
    run("chattr", "-i", HOST_KEY, check=False)
    overwrite(HOST_KEY)
    for path in (STATE / "secrets.cred", STATE / "settings.json"):
        overwrite(path)
    for unit in ("netclaw.service", "netclaw-model.service"):
        run("systemctl", "kill", "--signal=KILL", unit, check=False)
    # Remount read-only first, or the kernel could write cached data back afterwards.
    Path("/proc/sysrq-trigger").write_text("u")
    time.sleep(2)
    device = Path("/dev/disk/by-partlabel/NC_DATA")
    if device.exists():
        # The next boot sees an empty partition and creates a fresh filesystem.
        run("blkdiscard", "-f", device, check=False)
        with open(device, "wb", buffering=0) as stream:
            for _ in range(64):
                stream.write(b"\0" * 1024 * 1024)
            os.fsync(stream.fileno())
    if reboot:
        # A clean shutdown would try to save more state.
        Path("/proc/sysrq-trigger").write_text("b")


def requested(config):
    """A file named ZEROIZE on the CONFIG partition asks for a wipe at boot."""
    marker = Path(config) / MARKER
    if not marker.exists():
        return False
    marker.unlink()
    os.sync()
    return True
