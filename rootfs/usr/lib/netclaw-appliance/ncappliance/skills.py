"""Skill signing and admission.

OpenClaw skills are instructions and helper files that run with the agent's
rights. They are not separate processes. Admission therefore decides which
skills exist for the agent at all, and the capabilities of the admitted set
decide how tightly the one agent service is confined (see prepare.py).
"""
import hashlib
import os
import re
import shutil
import stat
import tempfile
import time
from pathlib import Path

from .common import (DATA, NETCLAW, RUN, ApplianceError, audit, canonical, read_json, safe_name, sign,
                     trusted_now, verify_signature)

MANIFEST, SIGNATURE = ".netclaw-skill.json", ".netclaw-skill.sig"
MAX_FILES, MAX_BYTES = 500, 20 * 1024 * 1024
# What a skill may ask for. net.outbound is recorded but not enforced per skill,
# because the agent itself needs the network to reach its model.
CAPABILITIES = {"exec", "net.outbound", "net.raw", "device.serial", "appliance.request"}
DEFAULT_CAPABILITIES = ["exec", "net.outbound"]


def tree_digest(root):
    """Hash every path, executable bit and content. Refuse anything but plain files."""
    root, entries, total = Path(root), [], 0
    for directory, names, files in os.walk(root, followlinks=False):
        for name in names + files:
            path = Path(directory) / name
            info = path.lstat()
            relative = path.relative_to(root).as_posix()
            if stat.S_ISDIR(info.st_mode):
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_mode & (stat.S_ISUID | stat.S_ISGID):
                raise ApplianceError(f"unsupported file type: {relative}")
            if relative in (MANIFEST, SIGNATURE):
                continue
            total += info.st_size
            if len(entries) >= MAX_FILES or total > MAX_BYTES:
                raise ApplianceError("skill is too large")
            executable = "x" if info.st_mode & 0o100 else "-"
            entries.append((relative, executable, hashlib.sha256(path.read_bytes()).hexdigest()))
    if not any(entry[0] == "SKILL.md" for entry in entries):
        raise ApplianceError("SKILL.md is missing")
    digest = hashlib.sha256()
    for entry in sorted(entries):
        digest.update("\0".join(entry).encode() + b"\n")
    return digest.hexdigest()


def frontmatter(root):
    """Read name, version and capabilities without a YAML dependency.

    Capabilities use one line: `netclaw-capabilities: [exec, net.raw]`.
    """
    text = (Path(root) / "SKILL.md").read_text(errors="replace")
    match = re.match(r"---\r?\n(.*?)\r?\n---", text, re.S)
    if not match:
        raise ApplianceError("SKILL.md has no frontmatter")
    fields = dict(re.findall(r"^([A-Za-z_-]+):[ \t]*(.*?)[ \t]*$", match[1], re.M))
    declared = fields.get("netclaw-capabilities")
    capabilities = None
    if declared is not None:
        capabilities = [item.strip(" '\"") for item in declared.strip("[]").split(",") if item.strip()]
    return fields.get("name", "").strip("'\""), fields.get("version", "0").strip("'\""), capabilities


def sign_skill(root, key, days, overrides=None, scratch=None):
    root = Path(root)
    name, version, capabilities = frontmatter(root)
    if name != root.name:
        raise ApplianceError(f"{root.name}: frontmatter name is {name!r}")
    if capabilities is None:
        capabilities = (overrides or {}).get(name, DEFAULT_CAPABILITIES)
    unknown = set(capabilities) - CAPABILITIES
    if unknown:
        raise ApplianceError(f"{name}: unknown capabilities {sorted(unknown)}")
    issued = int(os.environ.get("SOURCE_DATE_EPOCH", time.time()))
    manifest = {"schema": 1, "name": safe_name(name), "version": version, "sha256": tree_digest(root),
                "capabilities": sorted(capabilities), "issued": issued, "expires": issued + days * 86400}
    data = canonical(manifest)
    with tempfile.TemporaryDirectory(dir=scratch) as temporary:
        signature = sign(data, key, "skill", temporary)
    (root / MANIFEST).write_bytes(data)
    (root / SIGNATURE).write_bytes(signature)
    return manifest


def verify_skill(root, name, allowed):
    """Return (manifest, key) for an admissible skill, or raise with the reason."""
    root = Path(root)
    try:
        data = (root / MANIFEST).read_bytes()
        signature = (root / SIGNATURE).read_bytes()
    except FileNotFoundError:
        raise ApplianceError("unsigned") from None
    key = verify_signature(data, signature, "skill")
    manifest = read_json(root / MANIFEST)
    if manifest.get("schema") != 1 or manifest.get("name") != name or frontmatter(root)[0] != name:
        raise ApplianceError("manifest names a different skill")
    if manifest["expires"] <= trusted_now():
        raise ApplianceError("expired")
    if tree_digest(root) != manifest["sha256"]:
        raise ApplianceError("content does not match the signature")
    capabilities = set(manifest["capabilities"])
    if capabilities - CAPABILITIES:
        raise ApplianceError("unknown capability")
    if capabilities - set(allowed):
        raise ApplianceError("capability not allowed by profile: " + ",".join(sorted(capabilities - set(allowed))))
    return manifest, key


def sources(name):
    """Candidate directories: the image's own copy, then the downloaded catalog."""
    return [path for path in (NETCLAW / "workspace/skills" / name, DATA / "catalog/skills" / name) if path.is_dir()]


def admit(profile):
    """Build /run/netclaw/skills from verified copies only.

    Each skill is copied first and the copy is verified, so a change to the source
    during the check cannot slip in. Returns {name: manifest} for the admitted set.
    """
    allowed = profile["capabilities"]
    wanted = profile["skills"]
    if wanted == "*":
        wanted = sorted({p.name for base in (NETCLAW / "workspace/skills", DATA / "catalog/skills")
                         if base.is_dir() for p in base.iterdir() if p.is_dir()})
    staging, target = RUN / "skills.new", RUN / "skills"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, mode=0o755)
    admitted = {}
    for name in wanted:
        best, reasons = None, []
        for index, source in enumerate(sources(safe_name(name, "skill name"))):
            copy = staging / f".candidate-{index}"
            try:
                shutil.copytree(source, copy, symlinks=True)
                manifest, key = verify_skill(copy, name, allowed)
            except (ApplianceError, OSError, ValueError, KeyError, TypeError) as error:
                reasons.append(f"{error}")
                shutil.rmtree(copy, ignore_errors=True)
                continue
            if best is None or manifest["issued"] > best[0]["issued"]:
                best = (manifest, key, copy)
        if best:
            manifest, key, copy = best
            copy.rename(staging / name)
            admitted[name] = manifest
            audit("skill.admission", "allow", skill=name, version=manifest["version"],
                  sha256=manifest["sha256"], key=key, capabilities=manifest["capabilities"])
        else:
            audit("skill.admission", "deny", skill=name, reason="; ".join(reasons) or "not found")
        for leftover in staging.glob(".candidate-*"):
            shutil.rmtree(leftover)
    for directory, _, files in os.walk(staging):
        os.chmod(directory, 0o755)
        for file in files:
            path = Path(directory) / file
            os.chmod(path, 0o755 if path.stat().st_mode & 0o100 else 0o644)
    shutil.rmtree(target, ignore_errors=True)
    staging.rename(target)
    return admitted
