#!/usr/bin/env python3
"""Make a second signed update from a finished build, for the update tests.

    make_variant.py BUILD_OUT NEW_OUT --keys DIR --version N [--broken] [--probe]

The build must have used --keep-work. --broken removes the agent's start command, so
that the trial boot must fail and roll back. --probe adds sandbox_probe.sh to the
agent's start.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--version", type=int, required=True)
    parser.add_argument("--broken", action="store_true")
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args()
    old = json.loads((args.build / "update/manifest.json").read_text())
    args.output.mkdir(parents=True)
    raw = args.output / "root.raw"
    subprocess.run(["cp", "--sparse=always", args.build / "work/root.raw", raw], check=True)
    with open(raw, "r+b") as stream:
        stream.truncate(old["hash_offset"])
    image = {**json.loads((args.build / "image.json").read_text()), "version": args.version}
    (args.output / "image.json").write_text(json.dumps(image))
    commands = ["rm /etc/netclaw/image.json", f"write {args.output / 'image.json'} /etc/netclaw/image.json"]
    if args.broken:
        commands.append("rm /opt/netclaw-runtime/home/.local/bin/openclaw")
    if args.probe:
        dropin = args.output / "90-probe.conf"
        dropin.write_text("[Service]\nExecStartPre=/bin/sh /opt/netclaw/sandbox_probe.sh\n")
        commands += [f"write {REPO / 'tests/sandbox_probe.sh'} /opt/netclaw/sandbox_probe.sh",
                     f"write {dropin} /etc/systemd/system/netclaw.service.d/90-probe.conf"]
    for command in commands:
        subprocess.run(["debugfs", "-w", "-R", command, raw], check=True, capture_output=True)
    found = subprocess.run(["veritysetup", "format", f"--hash-offset={old['hash_offset']}", raw, raw], check=True, capture_output=True, text=True)
    roothash = re.search(r"Root hash:\s+([0-9a-f]{64})", found.stdout)[1]
    subprocess.run(["zstd", "-q", "-1", "-T0", raw, "-o", args.output / "root.img.zst"], check=True)
    shutil.copy(args.build / "update/boot.tar", args.output)
    subprocess.run([sys.executable, REPO / "tools/clawforge.py", "manifest", args.output, "--key", args.keys / "update.key", "--raw", raw,
                    "--board", old["board"], "--arch", old["arch"], "--roothash", roothash, "--version", str(args.version),
                    "--hash-offset", str(old["hash_offset"]), "--netclaw-commit", old["netclaw_commit"]], check=True)
    raw.unlink()


if __name__ == "__main__":
    main()
