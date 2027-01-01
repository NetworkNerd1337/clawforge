"""Boot slot selection, with one-shot trial boots on both supported boot paths.

rpi5     autoboot.txt on the CONFIG partition names the boot partition. The
         firmware's `tryboot` flag boots the other slot exactly once.
generic  systemd-boot entries live on the CONFIG partition (the ESP). The
         LoaderEntryOneShot EFI variable boots the other slot exactly once.

In both cases the saved default changes only after the new slot proves healthy,
so a power cut, a crash or a hang during a trial returns to the old slot.
"""
import os
import re
import tarfile
from pathlib import Path

from .common import ApplianceError, image_info, kernel_args, run, rooted, write_atomic

BOOT_NUMBER = {"a": 2, "b": 3}
EFI_GUID = "4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"


def other(slot):
    return {"a": "b", "b": "a"}[slot]


def running():
    slot = kernel_args().get("netclaw.slot")
    if slot not in ("a", "b"):
        raise ApplianceError("this system was not booted from an A/B slot")
    return slot


def partition(name):
    path = rooted(f"/dev/disk/by-partlabel/{name}")
    if not path.exists():
        raise ApplianceError(f"partition {name} is missing")
    return path


def autoboot_text(default):
    return ("[all]\ntryboot_a_b=1\n"
            f"boot_partition={BOOT_NUMBER[default]}\n"
            f"[tryboot]\nboot_partition={BOOT_NUMBER[other(default)]}\n")


def loader_text(default):
    return f"default netclaw-{default}.conf\ntimeout 0\neditor no\nconsole-mode keep\n"


def _config_file(board):
    return "autoboot.txt" if board == "rpi5" else "loader/loader.conf"


def committed(config):
    """Read the saved default slot from a mounted CONFIG partition."""
    board = image_info()["board"]
    text = (Path(config) / _config_file(board)).read_text()
    if board == "rpi5":
        found = re.search(r"\[all\][^\[]*?boot_partition=(\d)", text, re.S)
        return {str(number): slot for slot, number in BOOT_NUMBER.items()}[found[1]]
    return re.search(r"^default netclaw-([ab])\.conf$", text, re.M)[1]


def commit(config, slot):
    board = image_info()["board"]
    text = autoboot_text(slot) if board == "rpi5" else loader_text(slot)
    write_atomic(Path(config) / _config_file(board), text, 0o644)
    os.sync()


def install_boot_files(config, slot, archive, roothash, hash_offset):
    """Unpack the signed boot archive for one slot and bind it to its root hash."""
    board = image_info()["board"]
    substitutions = {"@SLOT@": slot, "@ROOTHASH@": roothash, "@HASHOFFSET@": str(hash_offset)}

    def unpack(directory):
        with tarfile.open(archive) as bundle:
            bundle.extractall(directory, filter="data")
        for relative in ("cmdline.txt", "entry.conf"):
            path = Path(directory) / relative
            if path.exists():
                text = path.read_text()
                for marker, value in substitutions.items():
                    text = text.replace(marker, value)
                path.write_text(text)

    if board == "rpi5":
        device = partition(f"NC_BOOT_{slot.upper()}")
        run("mkfs.vfat", "-F", "32", "-n", f"NCBOOT{slot.upper()}", device)
        point = Path("/run/netclaw/boot-slot")
        point.mkdir(parents=True, exist_ok=True)
        run("mount", "-t", "vfat", "-o", "umask=0077", device, point)
        try:
            unpack(point)
            os.sync()
        finally:
            run("umount", point)
    else:
        directory = Path(config) / "slots" / slot
        directory.mkdir(parents=True, exist_ok=True)
        unpack(directory)
        write_atomic(Path(config) / f"loader/entries/netclaw-{slot}.conf", (directory / "entry.conf").read_text(), 0o644)
        os.sync()


def trial_reboot(slot):
    """Reboot into a slot once, without changing the saved default."""
    if image_info()["board"] == "rpi5":
        run("systemctl", "reboot", "--reboot-argument=0 tryboot")
        return
    variable = Path(f"/sys/firmware/efi/efivars/LoaderEntryOneShot-{EFI_GUID}")
    if not variable.parent.is_dir() or not any(variable.parent.iterdir()):
        raise ApplianceError("this board's firmware has no EFI variables, so a one-time trial boot is not possible")
    if variable.exists():
        run("chattr", "-i", variable, check=False)
        variable.unlink()
    value = f"netclaw-{slot}.conf".encode("utf-16-le") + b"\0\0"
    with open(variable, "wb", buffering=0) as stream:
        stream.write((7).to_bytes(4, "little") + value)
    run("systemctl", "reboot")
