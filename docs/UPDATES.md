# Updates

## Partitions

```
 #  name        size      content
 1  NC_CONFIG   512 MiB   FAT   setup file, and the choice of slot
 2  NC_BOOT_A   256 MiB   FAT   Pi 5: kernel, initramfs, device tree, command line for A
 3  NC_BOOT_B   256 MiB   FAT   Pi 5: the same for B
 4  NC_ROOT_A     5 GiB   ext4 + verity hashes, read-only
 5  NC_ROOT_B     5 GiB   ext4 + verity hashes, read-only
 6  NC_DATA     the rest  ext4  settings, secrets, agent home, logs, models
```

Each slot has its own boot partition, which is one more than the original plan. Kernel,
initramfs and root hash belong to one root filesystem. With a shared boot partition, a bad
kernel update could not be undone. On UEFI boards the boot files are in
`slots/a` and `slots/b` on `NC_CONFIG`, and partitions 2 and 3 stay empty.

## What happens

1. The appliance reads `manifest.json` and checks its signature, board and version.
2. A person approves the version on the appliance's screen.
3. The root image goes to the unused slot. It is hashed on the way in, then read back
   from the card and hashed again. Then the boot files are written.
4. The appliance restarts into the new slot **once**, with the firmware's `tryboot` flag on
   the Pi 5, or systemd-boot's one-shot entry on UEFI.
5. If the agent answers within 7 minutes, the new slot becomes the default.
6. If not, the appliance restarts. The one-time flag is used up, so the old slot starts.
   The same happens after a crash, a hang caught by the watchdog, or a power cut.

Updates are full images. Deltas are not implemented.

## Publish an update

Build with the same keys. Copy `out/update/` to any web server:

```bash
sudo ./build-appliance.sh --board rpi5
rsync -a out/update/ web:/srv/netclaw/rpi5/
```

Set `"update_url": "https://updates.example.net/rpi5"` at setup. Then ask the agent to check for
an update, or choose **Update** on the screen. The signature protects the content, so plain
HTTP inside a closed network is acceptable.

**Without a network:** copy the files from `out/update/` to a USB stick's top folder, name its
filesystem `NC_UPDATE`, and choose **Update from USB stick**.

Version numbers are build times, such as `202701011630`. An older version installs only from
the screen, after a warning. The agent cannot ask for one.

## Keys

`tools/clawforge.py keys keys/` makes one key for skills and one for updates. Keep both
`.key` files off the build machine when you are not building. If you lose `update.key`, existing
appliances cannot be updated and must be written again.

To change a key, place the new public key next to the old one as `keys/update-2027.pem`, build
and install that version everywhere, and only then sign with the new key.
