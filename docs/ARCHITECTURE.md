# Architecture

## From power-on to agent

```
Firmware ─▶ kernel + initramfs of slot A or B
              │
              ├─ first start only: grow and format the data partition
              ├─ open the root filesystem through dm-verity (root hash from the command line)
              └─ mount /data, and overlays in memory over /etc and /var
                    │
                 systemd
                    ├─ netclaw-prepare     read setup, check skills, build the agent's sandbox
                    │     └─▶ netclaw      the OpenClaw gateway with NetClaw, as user "netclaw"
                    ├─ netclaw-console     the menu on the screen
                    ├─ netclaw-boot-check  keep a healthy trial slot, or restart into the old one
                    ├─ netclaw-broker      answers requests from the agent
                    └─ netclaw-model       optional local model (llama.cpp)
```

## Who may do what

| Part | Runs as | Can |
|---|---|---|
| Agent (`netclaw`) | `netclaw`, no capabilities | Use the network, run commands in its sandbox, write to its own home |
| Broker | root, short-lived | Read one small request from a fixed list. Record it. Nothing else. |
| Console | root | Everything on the menu, only from the attached keyboard |
| Prepare | root, once per start | Decrypt secrets, admit skills, write the agent's configuration |

The agent reaches the rest of the system only through one folder, `/run/netclaw/requests`, and only if its
profile allows `appliance.request`.

## What persists

| Path | Persists | Why |
|---|---|---|
| `/`, `/usr`, `/opt` | Read-only, verified | Replaced as a whole by an update |
| `/etc`, `/var`, `/run`, `/tmp` | No | In memory. Gone at restart. |
| `/data/appliance` | Yes | Settings and encrypted secrets. The agent cannot read it. |
| `/data/netclaw` | Yes | The agent's home, at `/var/lib/netclaw` |
| `/data/log` | Yes | System log and audit log, at `/var/log` |
| `/data/system`, `/data/catalog`, `/data/models` | Yes | Host key and machine id, fetched skills, local models |

## How NetClaw is installed

The build runs NetClaw's own installer in the new root, as an unprivileged user, from the current `main`
branch. It then moves the installed code out of the user's home into the read-only root, at
`/opt/netclaw-runtime`. At each start, `netclaw-prepare` mounts those parts back where NetClaw expects
them, read-only. So NetClaw finds its files, and the agent cannot change them.

## Choices, and why

| Choice | Reason |
|---|---|
| OpenClaw runtime | It is NetClaw's default and best tested |
| Debian 13 | Current stable release, with arm64 and a long support period |
| Raspberry Pi's kernel on the Pi 5 | Debian's does not yet support all of the board |
| Full images, not package updates | What was tested is exactly what runs, and going back is one restart |
| A boot partition for each slot | A bad kernel can be undone too |
| `openssl` and Ed25519 for signatures | Small, standard, and needs no service |
| Approval on the local screen | A message in a chat can be forged or talked out of a model. A key press at the device cannot. |

Partition layout: [Updates](UPDATES.md). Threats and limits: [Security](SECURITY.md).
