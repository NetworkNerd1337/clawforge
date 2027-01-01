# Other boards

`--board generic` makes an image for arm64 boards with UEFI firmware that can store variables.
It uses Debian's own mainline kernel and systemd-boot. This is the image that the automatic
tests boot in QEMU.

| Board firmware | What to do |
|---|---|
| UEFI, including boards with EDK II | Use `--board generic`. |
| U-Boot with EFI support | `--board generic` starts, but many U-Boot builds cannot store EFI variables while the system runs. Updates then stop with a clear message before the restart. Add a slot backend that uses U-Boot's `bootcount` and `altbootcmd`. |
| Anything else | Add a board, as below. |

## Add a board

1. `board/<name>/packages.txt`: kernel and firmware packages. Prefer Debian's `linux-image-arm64`.
   It needs `dm_verity`, `overlay`, `ext4`, `vfat`, zram, nftables, and the board's storage and network
   drivers.
2. `board/<name>/cmdline.txt` or `entry.conf`, with the `@SLOT@`, `@ROOTHASH@` and `@HASHOFFSET@` marks.
3. `collect_boot` and `make_disk_image` in `build-appliance.sh`: which boot files go where, including
   the device tree and any bootloader that must be at a fixed place on the disk.
4. `slots.py`: how to read the default slot, change it, and start the other slot once. The last one
   matters most. Without a true one-time boot, a bad update cannot undo itself.

## Why the Pi 5 uses Raspberry Pi's kernel

Debian 13's kernel does not fully support the Pi 5's RP1 chip, which drives USB and Ethernet.
The Pi image therefore takes the kernel and the Wi-Fi firmware from Raspberry Pi's archive.
Everything else comes from Debian. Package pins enforce that.

## Memory

The agent used about 770 MB here with one idle session. MCP servers add to that.

| Board | Advice |
|---|---|
| 4 GB | Cloud model only. |
| 8 GB | Cloud model, plus the 4B model (Q4_K_M, 2.5 GB, 16k context) for short jobs. |
| 16 GB | Room for a 7B to 8B model at Q4_K_M, if you add one to `config/models.json`. |

An 8B model at Q4 needs about 5 GB and its context another 1 to 2 GB. On an 8 GB board that leaves
too little for the agent. Swap is compressed memory (zram, half of RAM, at most 4 GB). There is no swap
on the card: it is slow and wears the card out. If memory runs out, the model stops first.

OpenClaw's own documentation advises against small local models as the main agent, because they
follow injected instructions more easily. The local model therefore only writes titles and
does similar short internal jobs, unless you choose the provider `local`.
