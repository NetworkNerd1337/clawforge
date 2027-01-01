import hashlib
import io
import json
import os
import subprocess
import tarfile

import pytest


@pytest.fixture
def source(device):
    """A complete signed update in a directory."""
    def make(version=200, key="update", purpose="update", **changes):
        folder = device.tmp / f"update-{version}-{key}"
        folder.mkdir()
        raw = os.urandom(3 * 1024 * 1024 + 4096)
        (folder / "raw").write_bytes(raw)
        subprocess.run(["zstd", "-q", folder / "raw", "-o", folder / "root.img.zst"], check=True)
        packed = (folder / "root.img.zst").read_bytes()
        with tarfile.open(folder / "boot.tar", "w") as bundle:
            text = b"netclaw.slot=@SLOT@ netclaw.roothash=@ROOTHASH@ netclaw.hashoffset=@HASHOFFSET@\n"
            info = tarfile.TarInfo("cmdline.txt")
            info.size = len(text)
            bundle.addfile(info, io.BytesIO(text))
        manifest = {"schema": 1, "version": version, "board": "rpi5", "arch": "arm64", "roothash": "ab" * 32, "hash_offset": 4096,
                    "root": {"name": "root.img.zst", "size": len(packed), "sha256": hashlib.sha256(packed).hexdigest(),
                             "raw_size": len(raw), "raw_sha256": hashlib.sha256(raw).hexdigest()},
                    "boot": {"name": "boot.tar", "sha256": hashlib.sha256((folder / "boot.tar").read_bytes()).hexdigest()}, **changes}
        common = device.module("common")
        data = common.canonical(manifest)
        (folder / "manifest.json").write_bytes(data)
        (folder / "manifest.sig").write_bytes(common.sign(data, device.keys / f"{key}.key", purpose, device.tmp))
        return folder
    return make


@pytest.fixture
def slot(device):
    path = device.tmp / "slot"
    path.write_bytes(b"\xff" * (4 * 1024 * 1024))
    return path


def test_valid(device, source, slot):
    update = device.module("update")
    folder = source()
    manifest = update.check(folder)
    assert update.newer(manifest)
    update.write_root(folder, manifest["root"], slot)
    assert slot.read_bytes()[:manifest["root"]["raw_size"]] == (folder / "raw").read_bytes()


@pytest.mark.parametrize("arguments,text", [
    ({"key": "other"}, "trusted key"), ({"key": "skill"}, "trusted key"), ({"purpose": "skill"}, "trusted key"),
    ({"board": "generic"}, "different hardware"), ({"roothash": "x; reboot"}, "malformed")])
def test_refused_manifests(device, source, arguments, text):
    with pytest.raises(Exception, match=text):
        device.module("update").check(source(**arguments))


def test_edited_manifest(device, source):
    folder = source()
    path = folder / "manifest.json"
    path.write_text(path.read_text().replace('"version":200', '"version":999'))
    with pytest.raises(Exception, match="trusted key"):
        device.module("update").check(folder)


def test_old_version_is_not_newer(device, source):
    update = device.module("update")
    assert not update.newer(update.check(source(version=100)))


def test_corrupt_download(device, source, slot):
    update = device.module("update")
    folder = source()
    manifest = update.check(folder)
    data = bytearray((folder / "root.img.zst").read_bytes())
    data[len(data) // 2] ^= 1
    (folder / "root.img.zst").write_bytes(data)
    with pytest.raises(Exception, match="does not match|did not decompress"):
        update.write_root(folder, manifest["root"], slot)


def test_too_large_for_slot(device, source):
    update = device.module("update")
    folder = source()
    small = device.tmp / "small"
    small.write_bytes(b"x" * 1024)
    with pytest.raises(Exception, match="does not fit"):
        update.write_root(folder, update.check(folder)["root"], small)


def test_file_names_cannot_leave_the_source(device):
    with pytest.raises(Exception, match="unsafe"):
        device.module("update").open_source("/tmp", "../etc/passwd")


def test_slot_files_round_trip(device, tmp_path):
    slots = device.module("slots")
    for slot in "ab":
        slots.commit(tmp_path, slot)
        assert slots.committed(tmp_path) == slot
    text = (tmp_path / "autoboot.txt").read_text()
    assert "[all]\ntryboot_a_b=1\nboot_partition=3\n[tryboot]\nboot_partition=2\n" == text


@pytest.mark.parametrize("default,healthy,expected,after", [("a", True, "committed", "b"), ("a", False, "rollback", "a"), ("b", True, "normal", "b")])
def test_trial(device, tmp_path, monkeypatch, default, healthy, expected, after):
    """Running from slot b: commit it, roll back from it, or do nothing."""
    update, slots, setup = (device.module(name) for name in ("update", "slots", "setup"))
    slots.commit(tmp_path, default)
    monkeypatch.setattr(slots, "running", lambda: "b")
    monkeypatch.setattr(setup, "config_partition", lambda action: action(tmp_path))
    calls = []
    monkeypatch.setattr(update, "run", lambda *args, **_: calls.append(args))
    assert update.finish_trial(healthy) == expected
    assert slots.committed(tmp_path) == after
    assert bool(calls) == (expected == "rollback")
