# Getting started

From an empty machine to a browser session with the agent. You need about an hour, most of it
waiting for the build.

## 1. What you need

| | |
|---|---|
| A build machine | Debian 13 or Ubuntu 24.04, about 25 GB free, direct internet access, root rights. An arm64 machine is much faster. A virtual machine is fine. |
| A target | A Raspberry Pi 5 with 8 GB or 16 GB of memory (4 GB works without a local model), **or** [a virtual machine](VIRTUAL-MACHINE.md) |
| A card or SSD | 16 GB or larger. An SSD is faster and lasts longer. |
| A model provider | An API key from Anthropic, xAI, OpenAI, Google or OpenRouter, or your own OpenAI-compatible server |
| For the first start | A screen and USB keyboard. They are also needed to approve each new browser. |

## 2. Build the image

To only try it out, you can [download a test image](VIRTUAL-MACHINE.md#test-images-from-github) and go to step 3.

```bash
sudo apt-get update
sudo apt-get install -y debootstrap debian-archive-keyring cryptsetup-bin dosfstools mtools fdisk \
  e2fsprogs zstd gpg curl git openssl python3 dpkg
# Only on an x86 machine, to run the arm64 parts:
sudo apt-get install -y qemu-user-static binfmt-support

git clone https://github.com/NetworkNerd1337/clawforge && cd clawforge
python3 tools/clawforge.py keys keys        # once; back these up, and keep them secret
sudo ./build-appliance.sh                   # for a Pi 5
```

`keys/` holds the keys that sign skills and updates. An appliance accepts only what your keys signed.
If you lose them, existing appliances cannot be updated. See [Updates](UPDATES.md#keys).

The result is in `out/`:

| File | Use |
|---|---|
| `netclaw-rpi5-arm64-<version>.img.zst` | Write this to a card |
| `update/` | Signed update for appliances that already run |
| `rootfs-rpi5-arm64-<version>.tar.zst` | The root filesystem, for inspection |
| `recovery-passphrase.txt` | Store it safely, then delete the file |
| `image.json`, `packages.txt`, `SHA256SUMS` | Exactly what went in, and the hashes |

Options, pinned versions and repeat builds: [Build reference](BUILD-REFERENCE.md).

## 3. Write it to a card

The Pi 5 needs a bootloader from 2025 or later. On Raspberry Pi OS, run `sudo rpi-eeprom-update -a`
once and restart.

On Linux:

```bash
lsblk                                       # find the card, for example /dev/sdX
zstdcat out/netclaw-rpi5-arm64-*.img.zst | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
```

**This erases the disk you name. Check it twice.** On macOS or Windows, use Raspberry Pi Imager and
choose **Use custom**. If it does not accept the `.zst` file, unpack it first with `zstd -d`.

## 4. First start

**With a screen and keyboard.** Start the board and answer the questions on the screen.

**With a setup file.** Put the card back in your computer. On the `NCCONFIG` partition, copy
`netclaw-setup.example.json` to `netclaw-setup.json` and fill it in:

```json
{
  "provider": "anthropic",
  "api_key": "your key",
  "profile": "network-engineering",
  "hostname": "netclaw",
  "timezone": "America/New_York"
}
```

The appliance reads the file once, stores the secrets encrypted, and erases it. If something is wrong,
it leaves the file and writes the reason to `netclaw-setup-result.txt`. Wi-Fi, fixed addresses and
device credentials: [Configuration](CONFIGURATION.md).

The first start also makes the data partition and can take a few minutes.

## 5. Connect a browser

1. Open `https://<address>:18789/`. The appliance's screen shows the address and the certificate's
   fingerprint. Compare the fingerprint, then accept the browser's warning.
2. On the screen, choose **Show access token**. Enter the token in the browser as the *Gateway Token*, and
   select **Connect**.
3. On the screen, choose **Approve a browser** and pick yours.

Each new browser needs steps 2 and 3 once. That is deliberate: being at the screen is how the
appliance knows that a person is there.

Next: [Using the appliance](USING.md).
