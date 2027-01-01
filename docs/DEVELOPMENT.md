# Development

The source is in this repository. The product is the signed disk image that it builds. For a Pi 5 that is an
`.img` file that you write to a card, not an ISO.

## What is where

| Path | Content |
|---|---|
| `build-appliance.sh` | The image builder |
| `config/` | Versions, package lists, model list, capabilities of NetClaw's skills |
| `board/` | Kernel packages and boot files for each board |
| `rootfs/` | Files that go into the image as they are: units, initramfs scripts, firewall |
| `rootfs/usr/lib/netclaw-appliance/` | The appliance's own program, in Python without dependencies |
| `profiles/`, `skills/` | Profiles, and the appliance's own skills |
| `tools/clawforge.py` | Keys, skill signatures, catalogs, update manifests |
| `tools/wiki.py` | Turns `docs/` into the wiki's pages |
| `tests/` | See below |

In `ncappliance/`: `prepare` builds the sandbox, `skills` signs and admits, `setup` checks settings, `secrets`
encrypts, `update` and `slots` install and switch, `health` decides about a trial, `broker` answers the agent,
`console` is the menu, `wipe` and `recovery` do what they say.

## Tests

```bash
sudo apt-get install -y python3-pytest shellcheck
python3 -m pytest tests                     # logic, a few seconds, no root
shellcheck -x -S warning build-appliance.sh rootfs/etc/initramfs-tools/hooks/netclaw \
  rootfs/etc/initramfs-tools/scripts/*/netclaw
```

Start a real image in QEMU, install a good update, then a broken one:

```bash
sudo apt-get install -y qemu-system-arm qemu-efi-aarch64 ipxe-qemu
sudo ./build-appliance.sh --board generic --dev-console --keep-work
sudo python3 tests/make_variant.py out good --keys keys --version 999901010000 --probe
sudo python3 tests/make_variant.py out broken --keys keys --version 999901010001 --broken
sudo python3 tests/boot_test.py out --work vm --good good --probe --broken broken --shots shots
```

`boot_test.py` has no way in that a person does not have. It uses the setup file, the network port, the
keyboard and the screen, and reads the data partition after the machine is off. `--probe` adds a script that
tries, as the agent, to do about 20 things that must be impossible.

`tests/check-rpi5-image.sh out` checks a Pi 5 image without a Pi: boot files, root hash, and initramfs.

## GitHub Actions

Each pull request runs the logic tests, builds the Pi 5 image and both generic images, checks the Pi 5 image,
and runs the QEMU test on the others. Changes to the guides alone do not start it. Images are signed with
keys made for that run.

When the guides change on `main`, a second workflow publishes them to the wiki. Edit them in `docs/`, because
changes made in the wiki are overwritten.

To try a branch before it is merged, build its images on GitHub: see
[Test images from GitHub](VIRTUAL-MACHINE.md#test-images-from-github).

## Change things safely

- **The initramfs scripts** use only the tools in `/netclaw/` there. Shells in an initramfs differ.
- **Anything that the agent can write** must not be used by root without care. `prepare_home` works with the
  agent's own rights for that reason.
- **Partition sizes and names** are fixed once an appliance is in the field.
- **A new capability** needs an entry in `skills.py`, its effect in `prepare.py`, and a line in
  [Security](SECURITY.md#capabilities).

## Make a release

1. Build on a trusted machine with your real keys, without `--dev-console`.
2. Test it on a Pi 5: first start, an update from the last release, and a rollback.
3. Publish the `.img.zst`, `SHA256SUMS`, `image.json` and `packages.txt` as a GitHub release.
4. Copy `out/update/` to your update server.
5. Keep the recovery passphrase. Never publish `recovery-passphrase.txt` or `keys/`.

Everyone who installs the same image shares its recovery passphrase hash and trusts your signing keys. People
who want their own should build their own image.
