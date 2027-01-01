"""Signed skill catalog: fetch skills a profile needs and the image does not hold."""
import hashlib
import io
import json
import shutil
import tarfile

from .common import DATA, ApplianceError, audit, log, safe_name, verify_signature
from .skills import MAX_BYTES, sources
from .update import fetch_small

TARGET = DATA / "catalog/skills"


def fetch_index(base):
    data = fetch_small(base, "index.json", 4 * 1024 * 1024)
    verify_signature(data, fetch_small(base, "index.sig"), "skill")
    index = json.loads(data)
    if index.get("schema") != 1:
        raise ApplianceError("the catalog has an unknown format")
    return index["skills"]


def install(base, name, entry):
    data = fetch_small(base, entry["file"], MAX_BYTES)
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ApplianceError("download does not match the catalog")
    staging = TARGET / f".{name}.new"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as bundle:
            if sum(member.size for member in bundle) > MAX_BYTES:
                raise ApplianceError("the skill is too large")
            bundle.extractall(staging, filter="data")
        shutil.rmtree(TARGET / name, ignore_errors=True)
        staging.rename(TARGET / name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def fetch_missing(base, names):
    """Best effort: an unreachable catalog must not stop the agent from starting.
    Whatever arrives here still has to pass admission."""
    missing = [name for name in names if not sources(safe_name(name, "skill name"))]
    if not missing:
        return
    try:
        index = fetch_index(base)
    except (ApplianceError, OSError, ValueError, KeyError) as error:
        log(f"skill catalog is not available: {error}")
        return
    for name in missing:
        if name not in index:
            continue
        try:
            install(base, name, index[name])
            audit("skill.download", "allow", skill=name, sha256=index[name]["sha256"])
        except (ApplianceError, OSError, ValueError, KeyError, tarfile.TarError) as error:
            audit("skill.download", "deny", skill=name, reason=str(error))
