# Troubleshooting

## Build

| Message | Cause |
|---|---|
| `missing tool: …` | Install the packages from [Getting started](GETTING-STARTED.md#2-build-the-image) |
| `no skill signing key in …` | Run `python3 tools/clawforge.py keys keys` once |
| `… exists from an earlier run` | Move or delete the old output folder |
| `Unusable NetClaw components: …` | NetClaw's `main` changed, or a download failed. Read `out/netclaw-install.log`. Use `NETCLAW_COMMIT` to build an earlier version. |
| `exec format error` on x86 | Install `qemu-user-static` and `binfmt-support` |
| Certificate or connection errors inside NetClaw's installer | The installer ignores proxy settings. The build machine needs direct internet access. |

## First start

| What you see | What to do |
|---|---|
| Nothing on a Pi 5's screen | Use the HDMI port next to the USB-C power connector. Update the bootloader. Write the card again. |
| Nothing in a virtual machine | Use the generic image, with UEFI firmware and Secure Boot off |
| `Not set up yet` although you made a setup file | Read `netclaw-setup-result.txt` next to it. Check that the name is exactly `netclaw-setup.json`. |
| `no network address yet` | Cable, DHCP, or Wi-Fi name, password and country |
| `Agent: active` for more than a few minutes | Slow card, or too little memory. Without hardware virtualization, a virtual machine needs several minutes. |
| `Agent: failed` | Look at **Audit log**. Then read the log in [recovery mode](RECOVERY.md). |

## Browser

| What you see | What to do |
|---|---|
| Certificate warning | Expected: the appliance makes its own certificate. Compare the fingerprint with the screen. |
| The page does not open | Use `https`, not `http`, and port 18789 |
| `Browser origin not allowed` | Open the appliance by its private IP address or its host name, with port 18789. `localhost`, another port, and public addresses are refused. For a forwarded port, see [Run it in a virtual machine](VIRTUAL-MACHINE.md#with-a-forwarded-port). |
| Waiting for pairing | Choose **Approve a browser** on the screen |

## Agent

| What you see | What to do |
|---|---|
| Authentication or model errors | Wrong key, or a model that the provider retired. Choose **Change model provider and settings**. |
| A skill is missing | See [When a skill is missing](PROFILES-AND-SKILLS.md#when-a-skill-is-missing) |
| A tool server says that it needs credentials | Add them under `env`. See [Configuration](CONFIGURATION.md). |
| `Operation not permitted` | The sandbox refused it. The profile may need a capability. |

## Updates

| What you see | Meaning |
|---|---|
| `signature does not match a trusted key` | Built with other keys |
| `this update is for different hardware` | Wrong board or processor type |
| `this board's firmware has no EFI variables` | The virtual machine has no store for UEFI variables |
| The old version is back | The new one was not ready within 7 minutes. **Audit log** shows `update.trial unhealthy`. |

Still stuck: start [recovery mode](RECOVERY.md) and read
`journalctl -b -u netclaw -u netclaw-prepare`.
