"""Signed A/B updates.

Order matters here. The signed manifest is checked before anything is written. The
root image is hashed while it streams to the inactive slot, then the slot is read
back from the medium and hashed again. Boot files are written last. The running
slot and the saved default are never touched until the new slot reports healthy.
"""
import hashlib
import io
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlparse

from . import slots
from .common import (RUN, STATE, ApplianceError, audit, image_info, log, read_json, run, verify_signature, write_json)

PENDING, TRIAL = STATE / "update-pending.json", STATE / "update-trial.json"
MAX_MANIFEST = 64 * 1024
CHUNK = 1024 * 1024
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, stream, code, message, headers, target):
        if request.full_url.startswith("https:") and not target.startswith("https:"):
            raise ApplianceError("refusing a redirect from HTTPS to plain HTTP")
        return super().redirect_request(request, stream, code, message, headers, target)


def open_source(base, name, timeout=60):
    """Open one file from an update directory: an http(s) URL or a mounted path."""
    if not FILE_NAME.fullmatch(name):
        raise ApplianceError("unsafe file name in update")
    if urlparse(str(base)).scheme in ("http", "https"):
        return urllib.request.build_opener(HttpsOnly).open(urljoin(str(base).rstrip("/") + "/", name), timeout=timeout)
    return open(Path(base) / name, "rb")


def fetch_small(base, name, limit=MAX_MANIFEST):
    with open_source(base, name) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ApplianceError(f"{name} is too large")
    return data


def check(base):
    """Return the verified manifest at an update source."""
    import json
    try:
        data, signature = fetch_small(base, "manifest.json"), fetch_small(base, "manifest.sig")
    except OSError as error:
        raise ApplianceError(f"cannot read the update source: {error}") from None
    key = verify_signature(data, signature, "update")
    manifest, current = json.loads(data), image_info()
    if manifest.get("schema") != 1 or manifest.get("board") != current["board"] or manifest.get("arch") != current["arch"]:
        raise ApplianceError("this update is for different hardware")
    if not re.fullmatch(r"[0-9a-f]{64}", manifest["roothash"]):
        raise ApplianceError("the update has a malformed root hash")
    manifest["_key"] = key
    return manifest


def newer(manifest):
    return int(manifest["version"]) > int(image_info()["version"])


def _hash_device(device, size):
    digest = hashlib.sha256()
    with open(device, "rb", buffering=0) as stream:
        # Drop cached pages, so that this reads the medium and not memory.
        os.posix_fadvise(stream.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        left = size
        while left:
            block = stream.read(min(CHUNK, left))
            if not block:
                raise ApplianceError("the slot is shorter than the image")
            digest.update(block)
            left -= len(block)
    return digest.hexdigest()


def write_root(base, entry, device):
    """Stream, decompress and hash the root image into a block device."""
    with open(device, "rb") as probe:
        capacity = probe.seek(0, io.SEEK_END)
    if entry["raw_size"] > capacity:
        raise ApplianceError("the new root image does not fit the slot")
    digest, received = hashlib.sha256(), 0
    with open(device, "wb") as target, open_source(base, entry["name"]) as source:
        unpack = subprocess.Popen(["zstd", "-dcq", "--long=27"], stdin=subprocess.PIPE, stdout=target)
        try:
            while block := source.read(CHUNK):
                received += len(block)
                if received > entry["size"]:
                    raise ApplianceError("the download is larger than the manifest says")
                digest.update(block)
                unpack.stdin.write(block)
            unpack.stdin.close()
            if unpack.wait():
                raise ApplianceError("the root image did not decompress")
        except BrokenPipeError:
            raise ApplianceError("the root image did not decompress") from None
        finally:
            if unpack.poll() is None:
                unpack.kill()
                unpack.wait()
        os.fsync(target.fileno())
    if digest.hexdigest() != entry["sha256"]:
        raise ApplianceError("the root image does not match the manifest")
    if _hash_device(device, entry["raw_size"]) != entry["raw_sha256"]:
        raise ApplianceError("reading back the slot gave different data; the storage may be failing")


def install(base, manifest, allow_downgrade=False):
    """Write an update to the inactive slot and mark it for a trial boot.

    `manifest` is the verified one a person approved, so the source cannot offer
    a different version in between.
    """
    from .setup import config_partition
    if not newer(manifest) and not allow_downgrade:
        raise ApplianceError("the update is not newer than the running version")
    slot = slots.other(slots.running())
    device = slots.partition(f"NC_ROOT_{slot.upper()}")
    if os.path.realpath(device) in {os.path.realpath(line.split()[0]) for line in open("/proc/mounts")}:
        raise ApplianceError("the target slot is in use")
    log(f"installing version {manifest['version']} to slot {slot}")
    try:
        write_root(base, manifest["root"], device)
        boot, work = manifest["boot"], STATE / "update-work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, mode=0o700)
        try:
            data = fetch_small(base, boot["name"], 256 * 1024 * 1024)
            if hashlib.sha256(data).hexdigest() != boot["sha256"]:
                raise ApplianceError("the boot files do not match the manifest")
            (work / "boot.tar").write_bytes(data)
            config_partition(lambda config: slots.install_boot_files(
                config, slot, work / "boot.tar", manifest["roothash"], manifest["hash_offset"]))
        finally:
            shutil.rmtree(work, ignore_errors=True)
    except (ApplianceError, OSError) as error:
        audit("update.install", "failed", version=manifest["version"], slot=slot, reason=str(error))
        raise
    write_json(TRIAL, {"slot": slot, "version": manifest["version"], "from": image_info()["version"]})
    PENDING.unlink(missing_ok=True)
    audit("update.install", "written", version=manifest["version"], slot=slot, key=manifest["_key"])
    return slot


def finish_trial(healthy, reason=""):
    """After boot: keep a healthy trial slot, or go back to the old one."""
    from .setup import config_partition
    slot = slots.running()
    default = config_partition(slots.committed)
    trial = read_json(TRIAL, {})
    if slot == default:
        if trial:
            # The firmware is back on the old slot, so the trial did not survive.
            audit("update.trial", "rolled-back", version=trial["version"], slot=trial["slot"])
            TRIAL.unlink()
        return "normal"
    if not healthy:
        audit("update.trial", "unhealthy", slot=slot, reason=reason)
        run("systemctl", "reboot")
        return "rollback"
    config_partition(lambda config: slots.commit(config, slot))
    TRIAL.unlink(missing_ok=True)
    audit("update.trial", "committed", slot=slot, version=image_info()["version"])
    return "committed"


def usb_source(action):
    """Use an update directory on a stick labelled NC_UPDATE, mounted read-only."""
    device, point = Path("/dev/disk/by-label/NC_UPDATE"), RUN / "usb"
    if not device.exists():
        raise ApplianceError("no USB stick labelled NC_UPDATE is attached")
    point.mkdir(parents=True, exist_ok=True)
    run("mount", "-o", "ro,nodev,nosuid,noexec", device, point)
    try:
        return action(point)
    finally:
        run("umount", point)
