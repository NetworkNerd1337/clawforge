"""Paths, small file helpers and the hash-chained audit log."""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# Tests point NETCLAW_ROOT at a scratch directory. It is never set on a device.
ROOT = Path(os.environ.get("NETCLAW_ROOT", "/"))


def rooted(path):
    return ROOT / str(path).lstrip("/")


ETC = rooted("/etc/netclaw")
TRUST = ETC / "trust"
DATA = rooted("/data")
STATE = DATA / "appliance"
RUN = rooted("/run/netclaw")
AUDIT = rooted("/var/log/netclaw/audit.jsonl")
NETCLAW = rooted("/opt/netclaw")
SEED = rooted("/opt/netclaw-runtime/home")
HOME = "/var/lib/netclaw"
GATEWAY_PORT = 18789
LOCAL_MODEL_PORT = 8081
ZERO = "0" * 64


class ApplianceError(Exception):
    """An expected failure with a message fit for the console."""


def log(message):
    print(message, file=sys.stderr, flush=True)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        if default is not None:
            return default
        raise


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def write_atomic(path, data, mode=0o600, gid=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data if isinstance(data, bytes) else data.encode())
            if gid is not None:
                os.fchown(stream.fileno(), 0, gid)
            os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_json(path, value, mode=0o600, gid=None):
    write_atomic(path, json.dumps(value, indent=2, sort_keys=True) + "\n", mode, gid)


def run(*args, check=True, **options):
    options.setdefault("stdout", subprocess.PIPE)
    options.setdefault("stderr", subprocess.PIPE)
    result = subprocess.run([str(arg) for arg in args], **options)
    if check and result.returncode:
        detail = (result.stderr or b"").decode(errors="replace").strip()[-400:]
        raise ApplianceError(f"{args[0]} failed ({result.returncode}): {detail}")
    return result


def image_info():
    return read_json(ETC / "image.json", {"version": 0, "board": "unknown", "netclaw_commit": "unknown"})


def trusted_now():
    """Clock for expiry checks. The Pi 5 has no battery-backed clock by default,
    so time never counts as earlier than the image build."""
    return max(int(time.time()), int(image_info().get("build_epoch", 0)))


def kernel_args():
    text = rooted("/proc/cmdline").read_text()
    return dict(part.partition("=")[::2] for part in text.split())


def safe_name(value, what="name"):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value):
        raise ApplianceError(f"invalid {what}: {value!r}")
    return value


# --- audit -------------------------------------------------------------------

def audit(event, decision, **fields):
    """Append one record. Each record commits to the one before it, so an edit or
    a deletion in the middle is detectable with verify_audit()."""
    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    with open(AUDIT, "a+b") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        size = stream.seek(0, os.SEEK_END)
        stream.seek(max(0, size - 65536))
        lines = stream.read().splitlines()
        previous, sequence = ZERO, 0
        if lines:
            try:
                last = json.loads(lines[-1])
                previous, sequence = last["hash"], last["seq"] + 1
            except (ValueError, KeyError, TypeError):
                # A power cut can leave half a record. Keep that file as evidence
                # and start a new chain, rather than block every later boot.
                kept = AUDIT.with_name(f"audit-damaged-{int(time.time())}.jsonl")
                kept.write_bytes(AUDIT.read_bytes())
                stream.truncate(0)
                fields["previous_log"] = kept.name
        record = {"seq": sequence, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "event": event, "decision": decision, **fields, "prev": previous}
        record["hash"] = hashlib.sha256(canonical(record)).hexdigest()
        stream.write(canonical(record) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
        os.fchmod(stream.fileno(), 0o640)
    log(f"audit: {event} {decision} " + " ".join(f"{k}={v}" for k, v in fields.items()))
    return record


def verify_audit(path=None):
    """Return the number of valid records, or raise at the first broken one."""
    previous, count = ZERO, 0
    with open(path or AUDIT, "rb") as stream:
        for count, line in enumerate(stream, 1):
            try:
                record = json.loads(line)
                claimed = record.pop("hash")
            except (ValueError, KeyError, AttributeError):
                raise ApplianceError(f"audit record {count} is unreadable") from None
            if (record.get("prev") != previous or record.get("seq") != count - 1
                    or hashlib.sha256(canonical(record)).hexdigest() != claimed):
                raise ApplianceError(f"audit chain is broken at record {count}")
            previous = claimed
    return count


# --- signatures ---------------------------------------------------------------

def verify_signature(data, signature, purpose):
    """Check an Ed25519 signature against every pinned key for one purpose.

    Keys live in the read-only root as <purpose>-<name>.pem. A skill key cannot
    sign an update, and an update key cannot sign a skill. Returns the key name.
    """
    keys = sorted(TRUST.glob(f"{purpose}-*.pem"))
    if not keys:
        raise ApplianceError(f"no trusted {purpose} key is installed")
    if len(signature) != 64:
        raise ApplianceError("signature has the wrong length")
    RUN.mkdir(parents=True, exist_ok=True)
    stem = RUN / f".verify.{os.getpid()}"
    try:
        # The purpose is part of what is signed, which keeps the domains apart.
        stem.with_suffix(".data").write_bytes(purpose.encode() + b"\0" + data)
        stem.with_suffix(".sig").write_bytes(signature)
        for key in keys:
            result = run("openssl", "pkeyutl", "-verify", "-pubin", "-inkey", key, "-rawin",
                         "-in", stem.with_suffix(".data"), "-sigfile", stem.with_suffix(".sig"), check=False)
            if result.returncode == 0:
                return key.stem
    finally:
        stem.with_suffix(".data").unlink(missing_ok=True)
        stem.with_suffix(".sig").unlink(missing_ok=True)
    raise ApplianceError("signature does not match a trusted key")


def sign(data, private_key, purpose, scratch):
    """Build-host counterpart of verify_signature()."""
    source, target = Path(scratch) / "sign.data", Path(scratch) / "sign.sig"
    source.write_bytes(purpose.encode() + b"\0" + data)
    run("openssl", "pkeyutl", "-sign", "-inkey", private_key, "-rawin", "-in", source, "-out", target)
    return target.read_bytes()
