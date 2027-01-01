import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "rootfs/usr/lib/netclaw-appliance"))
sys.dont_write_bytecode = True


@pytest.fixture
def device(tmp_path, monkeypatch):
    """A scratch device root with fresh modules and its own trusted keys."""
    root = tmp_path / "root"
    monkeypatch.setenv("NETCLAW_ROOT", str(root))
    for name in [name for name in sys.modules if name.startswith("ncappliance")]:
        del sys.modules[name]
    (root / "etc/netclaw/trust").mkdir(parents=True)
    (root / "opt/netclaw/workspace/skills").mkdir(parents=True)
    (root / "etc/netclaw/image.json").write_text(
        '{"version": 100, "board": "rpi5", "arch": "arm64", "netclaw_commit": "x", "build_epoch": 1700000000}')
    keys = tmp_path / "keys"
    keys.mkdir()
    for purpose in ("skill", "update", "other"):
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", keys / f"{purpose}.key"], check=True)
        if purpose != "other":
            subprocess.run(["openssl", "pkey", "-in", keys / f"{purpose}.key", "-pubout", "-out",
                            root / f"etc/netclaw/trust/{purpose}-main.pem"], check=True)

    class Device:
        pass

    found = Device()
    found.root, found.keys, found.tmp = root, keys, tmp_path
    found.module = lambda name: importlib.import_module(f"ncappliance.{name}")
    return found


@pytest.fixture
def make_skill(device):
    def make(name="demo", where=None, key="skill", days=30, capabilities=None, body="hello", sign=True):
        where = Path(where or device.root / "opt/netclaw/workspace/skills") / name
        where.mkdir(parents=True)
        line = f"netclaw-capabilities: [{', '.join(capabilities)}]\n" if capabilities is not None else ""
        (where / "SKILL.md").write_text(f"---\nname: {name}\nversion: 1.0\n{line}---\n{body}\n")
        (where / "helper.py").write_text("print('ok')\n")
        if sign:
            device.module("skills").sign_skill(where, device.keys / f"{key}.key", days)
        return where
    return make
