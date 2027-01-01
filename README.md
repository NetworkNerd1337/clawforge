# ClawForge

ClawForge builds an appliance image that starts straight into
[NetClaw](https://github.com/automateyournetwork/netclaw), John Capobianco's network engineering
agent, on the OpenClaw runtime. It targets the Raspberry Pi 5 and also UEFI arm64 boards.

- No shell, desktop or SSH. You use the agent in a browser, and a small menu on the attached screen.
- The root filesystem is read-only and verified block by block.
- Only signed skills load. Every decision is logged.
- Two system slots. A bad update undoes itself.
- You bring a model provider: Anthropic, xAI, OpenAI, Google, OpenRouter, any OpenAI-compatible
  server, or a small local model.

**Status:** see [What has been tested](#what-has-been-tested). It has not run on a real Pi 5 yet.

## Build

On Debian 13 or Ubuntu 24.04, with about 25 GB free. An arm64 machine is much faster; on x86,
`qemu-user-static` runs the arm64 parts.

```bash
sudo apt-get update
sudo apt-get install -y debootstrap debian-archive-keyring cryptsetup-bin dosfstools mtools fdisk \
  e2fsprogs zstd gpg curl git openssl python3 dpkg
# Only on an x86 machine:
sudo apt-get install -y qemu-user-static binfmt-support

git clone https://github.com/NetworkNerd1337/clawforge && cd clawforge
python3 tools/clawforge.py keys keys        # once; back these up, and keep them secret
sudo ./build-appliance.sh                   # add --with-local-model for the local model
```

The result is in `out/`:

| File | Use |
|---|---|
| `netclaw-rpi5-arm64-<version>.img.zst` | Write this to a card |
| `update/` | Signed update for appliances that already run |
| `rootfs-rpi5-arm64-<version>.tar.zst` | The root filesystem, for inspection |
| `recovery-passphrase.txt` | Store it safely, then delete the file |
| `image.json`, `packages.txt` | Exactly what went in |

**NetClaw version.** Each build takes the newest commit of NetClaw's `main` branch and records it
in `image.json`. To repeat a build: `sudo NETCLAW_COMMIT=<commit> SNAPSHOT=20270101T000000Z ./build-appliance.sh`.

## Write it to a card

Use a 16 GB or larger card, or a USB SSD. The Pi 5 needs a bootloader from 2025 or later: on
Raspberry Pi OS, run `sudo rpi-eeprom-update -a` once first.

```bash
lsblk                                       # find the card, for example /dev/sdX
zstdcat out/netclaw-rpi5-arm64-*.img.zst | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
```

This erases the card. Raspberry Pi Imager also works: choose **Use custom**.

## First start

**With a screen and keyboard:** connect them and answer the questions.

**Without:** put the card back in your computer. On the `NCCONFIG` partition, copy
`netclaw-setup.example.json` to `netclaw-setup.json` and fill it in:

```json
{
  "provider": "anthropic",
  "api_key": "your key",
  "profile": "network-engineering",
  "hostname": "netclaw",
  "timezone": "America/New_York",
  "wifi": { "ssid": "Lab", "psk": "password", "country": "US" },
  "env": { "NETCLAW_USERNAME": "admin", "NETCLAW_PASSWORD": "device password" }
}
```

The appliance reads the file once, stores the secrets encrypted, and erases it. If something is
wrong it leaves the file and writes the reason to `netclaw-setup-result.txt`.

<details><summary>All settings</summary>

| Setting | Meaning |
|---|---|
| `provider` | `anthropic`, `xai`, `openai`, `google`, `openrouter`, `custom` or `local` |
| `api_key` | The provider's key. Not for `local`. |
| `model` | Such as `anthropic/claude-sonnet-5`. Empty uses a default. |
| `base_url` | For `custom`: an OpenAI-compatible address. `model` is then `custom/<id>`. |
| `local_model` | `qwen3-4b`: adds the local model next to a cloud provider |
| `profile`, `hostname`, `timezone` | |
| `wifi` | `ssid`, `psk`, `country`. Leave out for cable. |
| `address`, `gateway`, `dns` | Fixed address, such as `"10.0.0.5/24"`. Leave out for DHCP. |
| `update_url`, `catalog_url` | Where updates and extra signed skills come from |
| `env` | Credentials for NetClaw's tools, such as `NETBOX_URL`, `NETBOX_TOKEN` or `NVD_API_KEY` |
| `testbed` | The text of a pyATS testbed file, as one JSON string |

</details>

Then:

1. Open `https://<address>:18789/`. The screen shows the address and the certificate fingerprint.
   Compare the fingerprint, then accept the browser's warning.
2. Enter the access token: **Show access token** on the screen.
3. Choose **Approve a browser** on the screen.

Steps 2 and 3 need the appliance's screen once for each new browser. That is deliberate: it is how
the appliance knows that a person is there.

## Profiles

A profile is one file in `profiles/`. To add one, copy `minimal.json`, change it, and build:

```json
{
  "name": "data-center",
  "description": "Shown to people who choose a profile.",
  "components": ["pyats", "gait", "netbox"],
  "skills": ["appliance-control", "pyats-network", "netbox-reconcile"],
  "mcp_servers": ["pyats-mcp", "gait-mcp", "netbox-mcp"],
  "capabilities": ["appliance.request", "exec", "net.outbound"],
  "system_packages": []
}
```

- `components` are NetClaw's own names (`scripts/install.sh --list` in NetClaw). Together with
  `system_packages`, they are installed when the image is **built**, because the root is read-only.
- `skills` is a list, or `"*"` for all. A skill that is not in the image comes from `catalog_url`.
- `capabilities` is the most that skills in this profile may ask for. See [docs/SECURITY.md](docs/SECURITY.md).
- `remote_mcp` adds MCP servers by https address: `{"name": {"url": "https://…"}}`.
- `openclaw` may add the `channels`, `messages`, `session` and `cron` sections of `openclaw.json`.

To switch on a running appliance, use **Change profile** on the screen. The agent can ask for a
switch, but a person must approve it there.

**Extra skills without a new image:** put the skill folders in one folder, run
`python3 tools/clawforge.py catalog my-skills/ catalog/ --key keys/skill.key`, and serve
`catalog/` at `catalog_url`.

## More

- [Updates and partitions](docs/UPDATES.md)
- [Security: what is enforced, what is not, secure boot](docs/SECURITY.md)
- [Recovery over the serial port](docs/RECOVERY.md)
- [Other boards, and memory for local models](docs/PORTING.md)

## What has been tested

Testing is in progress. This section is filled in before the pull request is ready.

## Known limitations

- **No measured boot on the Pi 5.** It has no TPM. Secure boot is possible but permanent, so it is
  described and not switched on.
- **Skills share one process.** Capabilities limit the whole agent, not one skill.
- **NetClaw's `main` moves daily.** A build can fail because of a change there. Use `NETCLAW_COMMIT`
  to stay on a version that works.
- **Builds are repeatable, not identical.** Debian packages, Node.js and NetClaw can be pinned
  exactly. The Raspberry Pi archive keeps no history, and NetClaw's installer fetches Python
  packages that are not all locked, so two builds can differ.
- **No proxy support in the build.** NetClaw's installer drops proxy settings before it downloads, so the
  build machine needs direct internet access.
- **Python.** Debian 13 has Python 3.13. NetClaw needs 3.10 or newer, and prefers 3.12 for some parts.
- **Not included:** NetClaw's visual HUD, DefenseClaw, and the draw.io and RFC servers, which download
  code from npm each time they start.
- **Skill signatures last two years** (`SKILL_DAYS`). Install an update before then.
- **The clock.** A Pi 5 without an RTC battery does not know the time at power-on. Expiry checks
  then use the last saved time or the build time, whichever is later.

## Development

```bash
python3 -m pytest tests                     # logic tests, no root needed
sudo ./build-appliance.sh --board generic --dev-console --keep-work
sudo python3 tests/boot_test.py out --work vm --shots shots      # boots it in QEMU
```
