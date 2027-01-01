"""Download the optional local model and check it against the pinned hash."""
import hashlib
import os
import urllib.request
from pathlib import Path

from .common import NETCLAW, ApplianceError, audit, log, read_json
from .update import HttpsOnly

MODELS = Path("/opt/models")


def digest_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def ensure(name):
    model = read_json(NETCLAW / "models.json").get(name)
    if not model:
        raise ApplianceError(f"unknown model: {name}")
    target = MODELS / model["file"]
    if target.exists():
        if digest_file(target) == model["sha256"]:
            return target
        audit("model.verify", "deny", model=name, reason="hash mismatch")
        target.unlink()
    partial = target.with_suffix(".part")
    log(f"downloading {name}")
    digest, limit, received = hashlib.sha256(), model["max_bytes"], 0
    try:
        opener = urllib.request.build_opener(HttpsOnly)
        with opener.open(model["url"], timeout=60) as source, open(partial, "wb") as stream:
            while block := source.read(1024 * 1024):
                received += len(block)
                if received > limit:
                    raise ApplianceError("the model download is larger than expected")
                digest.update(block)
                stream.write(block)
            stream.flush()
            os.fsync(stream.fileno())
        if digest.hexdigest() != model["sha256"]:
            raise ApplianceError("the model does not match its pinned hash")
        partial.chmod(0o644)
        partial.rename(target)
    finally:
        partial.unlink(missing_ok=True)
    audit("model.download", "allow", model=name, sha256=model["sha256"])
    return target
