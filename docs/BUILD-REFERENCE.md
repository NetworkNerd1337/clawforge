# Build reference

```
sudo ./build-appliance.sh [options]
```

| Option | Meaning |
|---|---|
| `--board rpi5\|generic` | `rpi5` is the default. `generic` is for UEFI boards and virtual machines. |
| `--arch arm64\|amd64` | `arm64` is the default. `amd64` works with `generic` only. |
| `--out DIR` | Output folder. Default `./out`. |
| `--keys DIR` | Signing keys. Default `./keys`. |
| `--with-local-model` | Adds llama.cpp. The model itself is downloaded to the data partition at the first use. |
| `--dev-console` | Prints the system log on the serial port. **For tests only.** |
| `--keep-work` | Keeps the unpacked root filesystem. `tests/make_variant.py` needs it. |

## Variables

Put them after `sudo`, for example `sudo NETCLAW_COMMIT=<id> ./build-appliance.sh`. Defaults are in
`config/build.env`.

| Variable | Meaning |
|---|---|
| `NETCLAW_BRANCH`, `NETCLAW_COMMIT`, `NETCLAW_REPO` | Which NetClaw. The default is the newest commit on `main`. |
| `SUITE`, `MIRROR`, `SECURITY_MIRROR` | Debian release and mirrors |
| `SNAPSHOT` | A moment on snapshot.debian.org, such as `20270101T000000Z` |
| `NODE_VERSION`, `NODE_SHA256_arm64`, `NODE_SHA256_amd64` | Node.js and its hashes. Change them together. |
| `LLAMA_TAG`, `LLAMA_COMMIT` | llama.cpp |
| `VERSION` | The image's version number. Default: build time, such as `202701011630`. |
| `SKILL_DAYS` | How long skill signatures last. Default 730. |
| `CONFIG_MB`, `BOOT_MB`, `ROOT_MB` | Partition sizes. An update must fit the sizes that the device already has. |
| `RECOVERY_PASSPHRASE_FILE` | Use your own recovery passphrase |
| `ZEROIZE_GPIO`, `ZEROIZE_GPIO_CHIP` | Tamper input. See [Security](SECURITY.md#tamper-input). |

## Repeat a build

`out/image.json` records the NetClaw commit. Use it with a snapshot:

```bash
sudo NETCLAW_COMMIT=<commit> SNAPSHOT=20270101T000000Z ./build-appliance.sh
```

The result is equivalent, not identical. The Raspberry Pi archive keeps no history, and NetClaw's installer
fetches Python packages that are not all locked.

## Steps

1. Download NetClaw and Node.js, and check Node.js against its hash.
2. Make a minimal Debian system and install the packages in `config/packages.txt` and `board/<board>/`.
3. Run NetClaw's installer. Stop if any of its tool servers does not start.
4. Add the appliance's own files, and sign the skills.
5. Lock down: no login, no SSH, no sudo, no getty.
6. Build the initramfs. Remove the compiler, apt and caches.
7. Make the root image and its verity hashes, the signed update, and the disk image.

Everything in the image: `out/packages.txt`, and `out/netclaw-install.log` for NetClaw's part.
