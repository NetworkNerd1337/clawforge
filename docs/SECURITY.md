# Security

## What is enforced, and by what

| Rule | Enforced by |
|---|---|
| The root filesystem cannot change | dm-verity. Its root hash is on the kernel command line. A changed block restarts the machine. |
| Only signed, unexpired skills exist for the agent | `netclaw-prepare` verifies a copy of each skill, and only the copies are mounted, read-only, where OpenClaw looks for skills. OpenClaw's other skill and plugin folders are covered by an empty read-only mount. |
| The agent cannot change its own configuration, code or MCP list | Root-owned files, read-only mounts, and OpenClaw's immutable-config mode. |
| The agent cannot approve updates or profile changes | It can only leave a request. Approval happens on the appliance's own screen. |
| The agent has only the rights its skills declare | systemd sandboxing, built at each start (below). |
| Only signed updates install | Ed25519 signature on the manifest, then SHA-256 while writing and again after reading back. |
| No inbound access except HTTPS on port 18789 | nftables. A browser needs the access token, and then approval on the screen. |

Skills and updates use separate keys. A leaked skill key cannot sign an update.

## Skill admission

`tools/clawforge.py sign-skills` writes two files in each skill folder:
`.netclaw-skill.json` (name, version, tree hash, capabilities, issue and expiry dates) and
`.netclaw-skill.sig`. A skill is refused if it is unsigned, expired, changed in any way
(including added files, symlinks and execute bits), signed by an unknown key, renamed, or if
it asks for more than the profile allows.

Every decision is one line in `/var/log/netclaw/audit.jsonl`. Each line holds the hash of the
line before it, so edits and deletions in the middle show. Cutting lines off the end does not
show. Send the journal to another host if you need protection from that.

## Capabilities

A skill declares them in its `SKILL.md` frontmatter:

```yaml
netclaw-capabilities: [exec, device.serial]
```

| Capability | Effect when an admitted skill has it | Without it |
|---|---|---|
| `exec` | The agent may run commands | OpenClaw's command tools are denied |
| `net.raw` | `CAP_NET_RAW` and packet sockets | Neither |
| `device.serial` | USB serial adapters | No devices |
| `appliance.request` | May ask for updates and profiles | The request folder is not visible |
| `net.outbound` | Recorded only | Not enforced: the agent needs the network to reach its model |

NetClaw's own skills do not declare capabilities. They get `exec` and `net.outbound`, or
what `config/skill-capabilities.json` says.

**These limits apply to the whole agent, not to one skill.** An OpenClaw skill is text that the
model reads, not a program with its own process. If one admitted skill may use the serial
port, the agent may use it at any time. Choose profiles with that in mind.

## What this does not protect against

- **A skill that is signed but bad.** The signature says who approved it, not that it is safe.
  Your build signs NetClaw's whole current `main` branch. Review it before you build for
  production, and then build that commit with `NETCLAW_COMMIT`.
- **The agent misusing `exec`.** NetClaw's skills need command execution. The agent can run
  Python it wrote itself, and can read the keys it uses. It cannot make that permanent in
  system code, but it can write to its own workspace, including its memory files.
- **Theft of the card.** Secrets are encrypted with a key on the same card, because a Pi 5 has
  no TPM. The encryption makes wiping quick. It does not stop someone who has the card.
- **Someone with the card and a computer**, unless secure boot is on. They can edit the
  kernel command line or replace everything.

## Boot chain

What the image does now, and what it can do on a Pi 5:

```
Pi 5 boot ROM ──▶ EEPROM bootloader ──▶ kernel, initramfs, command line ──▶ root filesystem
      │ not checked        │ not checked by default        │ dm-verity, always on
      └── customer key in OTP (secure boot) closes both gaps
```

**Secure boot** on the Pi 5 stores the hash of your RSA-2048 key in one-time memory. The
bootloader then runs only a `boot.img` with a valid `boot.sig`. Since the command line with
the root hash is inside `boot.img`, the signature then covers the whole chain, including
the root filesystem. This repository does not set it up, because **it is permanent: a lost
key means a dead board.** To add it:

1. Follow [Raspberry Pi's usbboot guide](https://github.com/raspberrypi/usbboot) for the
   EEPROM and the key. Practise on a board you can lose.
2. For each slot, make a FAT image of the boot partition's files, with the slot letter and
   root hash already filled in. Name it `boot.img` and sign it with `rpi-eeprom-digest`.
3. Put `boot.img` and `boot.sig` on that slot's partition, with `boot_ramdisk=1` in its `config.txt`.
4. Change `install_boot_files` in `slots.py`, which fills in the slot letter on the device.
   A signed image cannot be edited there, so the update must carry one image for each slot.
5. Recovery mode edits the command line, so it then needs its own signed `boot.img`.

**Measured boot** is not possible on a stock Pi 5: there is no TPM, and the firmware keeps no
measurements. An SPI TPM added later could measure from the kernel on, but nothing vouches
for the kernel itself. For measured boot, choose a board with UEFI and a TPM 2.0.

## Tamper input

Build with `ZEROIZE_GPIO=17` (and `ZEROIZE_GPIO_CHIP` if it is not `gpiochip0`) to wipe the
appliance when that pin is pulled to ground. This is a placeholder: it works only while the
system is running, and it has not been tested on hardware. Test it with a board that holds
nothing you need.

Wiping destroys the encryption key first, then discards the data partition. Flash cards
can keep old copies of blocks out of reach. For strict requirements, destroy the card.
