# Recovery

The appliance has no login in normal operation. Recovery mode gives a root shell on the
serial port. It needs physical access to the boot medium and the recovery passphrase
from the build. Every attempt goes to the audit log.

## Start with the simple things

| Problem | What to do |
|---|---|
| Wrong key, model, network or host name | On the appliance's screen: **Change model provider and settings**. |
| No screen attached, setup file rejected | Read `netclaw-setup-result.txt` on the `NCCONFIG` partition, correct `netclaw-setup.json`, restart. |
| A new version does not work | Nothing. It returns to the old version by itself. If it hangs, switch the power off and on. |
| Both versions fail | Write the image again. This erases all data. |

## Serial recovery on a Raspberry Pi 5

You need a 3.3 V USB serial cable. The Pi 5 has a 3-pin UART connector between the two
micro-HDMI ports (`ttyAMA10`). The Raspberry Pi Debug Probe fits it directly. Do not use
a 5 V cable.

1. Power off. Put the card in another computer.
2. Open the running slot's boot partition. `autoboot.txt` on `NCCONFIG` names it: partition
   2 is `NCBOOTA`, partition 3 is `NCBOOTB`.
3. Edit `cmdline.txt`. It is one line; keep it one line. Replace `console=tty1 quiet` with:

   ```
   console=tty1 console=ttyAMA10,115200 netclaw.recovery=1
   ```

4. Connect the cable at 115200 baud, 8N1, and put the card back. For example:
   `sudo screen /dev/ttyUSB0 115200`
5. Power on. Enter the recovery passphrase.
6. **Undo step 3 when you are done.** While the flag is set, the agent does not start.

On other boards, edit `loader/entries/netclaw-<slot>.conf` on `NCCONFIG` in the same way,
with that board's serial device.

## In the recovery shell

```bash
cat /etc/netclaw/image.json                       # what is running
journalctl -b -1 -u netclaw -u netclaw-prepare    # the previous start
ls /data                                          # everything that persists
```

`/` is read-only and verified. Changes to `/etc` and `/var` vanish at restart, except
`/var/log`, `/var/lib/netclaw` and `/var/lib/systemd`.

To set the appliance up again but keep its history:

```bash
rm /data/appliance/settings.json /data/appliance/secrets.cred && systemctl reboot
```

## Wiping

Any one of these destroys all keys and data:

- On the screen: **Wipe this appliance**, then type `ZEROIZE`.
- Create a file named `ZEROIZE` on the `NCCONFIG` partition and start the appliance.
- From a root process: `touch /run/netclaw-zeroize`.
- A tamper switch, if the image was built with `ZEROIZE_GPIO` (see [SECURITY.md](SECURITY.md)).
