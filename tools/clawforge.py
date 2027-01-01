#!/usr/bin/env python3
"""Build-host tool for keys, skills, catalogs and update manifests.

  clawforge.py keys DIR                       create signing keys
  clawforge.py sign-skills DIR --key KEY      sign every skill folder in DIR
  clawforge.py catalog SKILLS OUT --key KEY   sign skills and publish a catalog
  clawforge.py manifest OUT --key KEY ...     sign an update
  clawforge.py recovery-hash FILE             hash the passphrase in FILE
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "rootfs/usr/lib/netclaw-appliance"))
sys.dont_write_bytecode = True
from ncappliance import recovery, skills  # noqa: E402
from ncappliance.common import ApplianceError, canonical, run, sign  # noqa: E402


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def signed(path, data, key, purpose):
    with tempfile.TemporaryDirectory() as scratch:
        signature = sign(data, key, purpose, scratch)
    path.write_bytes(data)
    path.with_suffix(".sig").write_bytes(signature)


def keys(args):
    """One key per purpose, so a leaked skill key cannot sign a system update."""
    args.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    for purpose in ("skill", "update"):
        private, public = args.directory / f"{purpose}.key", args.directory / f"{purpose}-{args.name}.pem"
        if private.exists():
            sys.exit(f"{private} already exists; refusing to replace a signing key")
        old = os.umask(0o077)
        run("openssl", "genpkey", "-algorithm", "ed25519", "-out", private)
        os.umask(old)
        run("openssl", "pkey", "-in", private, "-pubout", "-out", public)
        print(f"{private}  (keep secret)\n{public}")


def sign_all(directory, key, days):
    overrides = json.loads((REPO / "config/skill-capabilities.json").read_text())
    count = 0
    for root in sorted(path for path in Path(directory).iterdir() if (path / "SKILL.md").is_file()):
        skills.sign_skill(root, key, days, overrides)
        count += 1
    return count


def catalog(args):
    args.output.mkdir(parents=True, exist_ok=True)
    sign_all(args.skills, args.key, args.days)
    index = {}
    for root in sorted(path for path in args.skills.iterdir() if (path / skills.MANIFEST).is_file()):
        manifest = json.loads((root / skills.MANIFEST).read_text())
        buffer = io.BytesIO()
        with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as packed, tarfile.open(fileobj=packed, mode="w") as bundle:
            for path in sorted(root.rglob("*")):
                info = bundle.gettarinfo(path, path.relative_to(root).as_posix())
                info.uid = info.gid = info.mtime = 0
                info.uname = info.gname = ""
                with open(path, "rb") if path.is_file() else io.BytesIO() as stream:
                    bundle.addfile(info, stream)
        data, name = buffer.getvalue(), f"{root.name}-{manifest['version']}.tar.gz"
        (args.output / name).write_bytes(data)
        index[root.name] = {"version": manifest["version"], "file": name, "sha256": hashlib.sha256(data).hexdigest()}
    signed(args.output / "index.json", canonical({"schema": 1, "skills": index}), args.key, "skill")
    print(f"{len(index)} skills in {args.output}")


def manifest(args):
    root, boot = args.output / "root.img.zst", args.output / "boot.tar"
    value = {"schema": 1, "version": args.version, "board": args.board, "arch": args.arch,
             "netclaw_commit": args.netclaw_commit, "roothash": args.roothash, "hash_offset": args.hash_offset,
             "root": {"name": root.name, "size": root.stat().st_size, "sha256": sha256(root),
                      "raw_size": args.raw.stat().st_size, "raw_sha256": sha256(args.raw)},
             "boot": {"name": boot.name, "sha256": sha256(boot)}}
    signed(args.output / "manifest.json", canonical(value), args.key, "update")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    one = actions.add_parser("keys")
    one.add_argument("directory", type=Path)
    one.add_argument("--name", default="main")
    one = actions.add_parser("sign-skills")
    one.add_argument("directory", type=Path)
    one = actions.add_parser("catalog")
    one.add_argument("skills", type=Path)
    one.add_argument("output", type=Path)
    for name in ("sign-skills", "catalog"):
        actions.choices[name].add_argument("--key", type=Path, required=True)
        actions.choices[name].add_argument("--days", type=int, default=730)
    one = actions.add_parser("manifest")
    one.add_argument("output", type=Path)
    one.add_argument("--key", type=Path, required=True)
    one.add_argument("--raw", type=Path, required=True)
    for name in ("board", "arch", "roothash", "netclaw-commit"):
        one.add_argument(f"--{name}", required=True)
    one.add_argument("--version", type=int, required=True)
    one.add_argument("--hash-offset", type=int, required=True)
    one = actions.add_parser("recovery-hash")
    one.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "sign-skills":
            print(f"{sign_all(args.directory, args.key, args.days)} skills signed")
        elif args.action == "recovery-hash":
            print(recovery.hash_passphrase(args.file.read_text().strip()))
        else:
            {"keys": keys, "catalog": catalog, "manifest": manifest}[args.action](args)
    except ApplianceError as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
