# ClawForge

ClawForge builds an appliance image that starts straight into
[NetClaw](https://github.com/automateyournetwork/netclaw), John Capobianco's network engineering
agent, on the OpenClaw runtime. It targets the Raspberry Pi 5, and also runs on UEFI arm64 boards
and in virtual machines.

- No shell, desktop or SSH. You use the agent in a browser, and a small menu on the attached screen.
- The root filesystem is read-only and verified block by block.
- Only signed skills load. Every decision is logged.
- Two system slots. A bad update undoes itself.
- You bring a model provider: Anthropic, xAI, OpenAI, Google, OpenRouter, any OpenAI-compatible
  server, or a small local model.

**Status:** see [What has been tested](#what-has-been-tested). It has not run on a real Pi 5 yet.

![The appliance's screen after setup](docs/images/screen.png)

This repository is where the project is developed. What you install is the signed disk image that it builds.
There is no official release yet.

## Quick start

On Debian 13 or Ubuntu 24.04, with about 25 GB free. An arm64 machine is much faster.

```bash
sudo apt-get update
sudo apt-get install -y debootstrap debian-archive-keyring cryptsetup-bin dosfstools mtools fdisk \
  e2fsprogs zstd gpg curl git openssl python3 dpkg
sudo apt-get install -y qemu-user-static binfmt-support      # only on an x86 machine

git clone https://github.com/NetworkNerd1337/clawforge && cd clawforge
python3 tools/clawforge.py keys keys        # once; back these up, and keep them secret
sudo ./build-appliance.sh                   # add --with-local-model for the local model

lsblk                                       # find the card. The next line erases it.
zstdcat out/netclaw-rpi5-arm64-*.img.zst | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
```

Start the Pi 5 with a screen and keyboard, answer the questions, and open the address on the screen.
The full walk-through is in [Getting started](docs/GETTING-STARTED.md).

## Documentation

| Guide | For |
|---|---|
| [Getting started](docs/GETTING-STARTED.md) | Build, write, first start, first browser |
| [Run it in a virtual machine](docs/VIRTUAL-MACHINE.md) | Mac, QEMU and Proxmox VE |
| [Configuration](docs/CONFIGURATION.md) | Every setting, providers, examples |
| [Using the appliance](docs/USING.md) | The screen's menu, the browser, the logs |
| [Profiles and skills](docs/PROFILES-AND-SKILLS.md) | Add a profile, write and sign a skill |
| [Updates](docs/UPDATES.md) | Partition diagram, publishing, signing keys |
| [Security](docs/SECURITY.md) | What is enforced, what is not, secure boot |
| [Recovery](docs/RECOVERY.md) | Root access over the serial port, wiping |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Messages and what they mean |
| [Architecture](docs/ARCHITECTURE.md) | How the parts fit, and why |
| [Build reference](docs/BUILD-REFERENCE.md) | Options, pinned versions, repeat builds |
| [Other boards, and memory](docs/PORTING.md) | New hardware, local model sizes |
| [Development](docs/DEVELOPMENT.md) | Code layout, tests, releases |

## What has been tested

On 1 January 2027, with NetClaw commit `816931ce`.

| Check | Where | Result |
|---|---|---|
| NetClaw installs on Debian 13 arm64, and its tool servers start | All images, GitHub Actions | pyATS 45 tools, GAIT 23, Junos 10, subnet calculator 1. NetBox, NVD and multivendor need your credentials. |
| First start, setup file, encrypted keys, signed skills, agent answers on HTTPS | Generic images for arm64 and x86 in QEMU | Passed |
| A good update goes to slot B, starts there, and is kept | Same | Passed |
| A broken update undoes itself | Same | Passed |
| 26 attempts from inside the agent's sandbox, such as adding a skill, editing its configuration or approving its own update | Same | All refused or allowed as intended |
| Setup questions on the screen, serial recovery, wipe | x86 stand-in image in QEMU | Passed |
| A browser with the right token stays out until it is approved on the screen | Same, with Chromium | Passed |
| Boot files, root hash and initramfs of the Pi 5 image | Without a Pi | Passed |

**Not tested yet:**

- **Anything on a real Raspberry Pi 5**: starting at all, HDMI, Ethernet, Wi-Fi, the `tryboot` one-time start,
  the watchdog, the serial connector, and the tamper input.
- UTM and Proxmox VE. QEMU is the same engine that both use, but their steps have not been tried.
- Real work with a real model key and real network devices.
- The local model on the appliance, updates from a USB stick, and a skill catalog on a real server.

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
