# Run it in a virtual machine

Use the **generic** image. The Pi 5 image has Raspberry Pi's kernel and no UEFI loader, so it does not
start in a virtual machine.

## Which image

| Your computer | Build with | Hypervisors |
|---|---|---|
| Mac with Apple silicon | `--board generic --arch arm64` | UTM, or QEMU |
| Mac with an Intel processor, or a PC | `--board generic --arch amd64` | QEMU/KVM, Proxmox VE, UTM |
| Proxmox VE | `--board generic --arch amd64` | Proxmox VE runs on x86 servers and PCs, not inside macOS |

The guest must have the same kind of processor as the computer. The other kind also runs, by emulation,
but it is many times slower.

The supported target is arm64. `--arch amd64` is for trying things out.

The automatic tests start both generic images in QEMU. The steps for UTM and Proxmox below follow
those products' documentation and **have not been tried by this project yet**.

## What the machine needs

| Setting | Value |
|---|---|
| Firmware | UEFI with stored variables (OVMF or AAVMF). Secure Boot **off**. |
| Processor and memory | 2 cores or more, 4 GB or more |
| Disk | The unpacked `.img` as a VirtIO disk, made 16 GB or larger before the first start |
| Network | VirtIO. Bridged is simplest. With NAT, see [below](#with-a-forwarded-port). |
| Screen and keyboard | Needed. The menu is on the screen and not on a serial port. |

The image fills the disk at the first start only. Make the disk as large as you want it before that.

## Get the image

Build it on any Debian 13 or Ubuntu 24.04 machine. An arm64 Linux virtual machine on the same Mac works
and is fast:

```bash
sudo ./build-appliance.sh --board generic --arch arm64
zstd -d out/netclaw-generic-arm64-*.img.zst -o netclaw.img
truncate -s 32G netclaw.img
```

The package list is in [Getting started](GETTING-STARTED.md#2-build-the-image).

Or [let GitHub build it](#test-images-from-github).

## UTM on a Mac with Apple silicon

1. Install [UTM](https://mac.getutm.app/). On the Mac, unpack the image (`brew install zstd`, then
   `zstd -d netclaw-generic-arm64-*.img.zst -o netclaw.img`) and enlarge it with `truncate -s 32G netclaw.img`
   (`brew install coreutils` gives `gtruncate` if your Mac has no `truncate`).
2. Create a new machine: **Virtualize**, then **Other** or **Linux**. Do **not** choose Apple
   Virtualization. Use the QEMU backend. Skip the boot image.
3. Give it 4096 MB or more, and at least 2 cores.
4. Before you start it, open its settings:
   - **QEMU**: *UEFI Boot* on.
   - **Drives**: delete the empty disk. Add a drive, choose **Import**, and select `netclaw.img`. Set the
     interface to **VirtIO**.
   - **Network**: *Bridged*, or *Shared Network*. Shared is reachable from the Mac itself.
5. Start it. Answer the questions in its window.
6. Open the address that it shows in the Mac's browser.

## QEMU on Linux

```bash
sudo apt-get install -y qemu-system-arm qemu-efi-aarch64 ipxe-qemu      # arm64 computer
cp /usr/share/AAVMF/AAVMF_VARS.fd vars.fd
qemu-system-aarch64 -M virt -enable-kvm -cpu host -smp 4 -m 4096 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/AAVMF/AAVMF_CODE.no-secboot.fd \
  -drive if=pflash,format=raw,file=vars.fd \
  -drive if=virtio,format=raw,file=netclaw.img \
  -device virtio-gpu-pci -device qemu-xhci -device usb-kbd -device virtio-rng-pci \
  -netdev user,id=n,hostfwd=tcp:127.0.0.1:18789-:18789 -device virtio-net-pci,netdev=n
```

Keep `vars.fd`: updates use it to start the other slot once. Without `/dev/kvm`, replace
`-enable-kvm -cpu host` with `-cpu cortex-a76`. This command forwards a port, so read the next section.

For `--arch amd64`, install `qemu-system-x86 ovmf`, and use `qemu-system-x86_64 -M q35` with
`/usr/share/OVMF/OVMF_CODE_4M.fd` and `OVMF_VARS_4M.fd`.

## With a forwarded port

If the machine is behind NAT, forward port 18789 to **the same port number** on your computer. Then give the
appliance's host name to your computer, because the page refuses `localhost`:

```bash
echo "127.0.0.1 netclaw" | sudo tee -a /etc/hosts       # the host name from the setup
```

Open `https://netclaw:18789/`. `localhost` is refused on purpose: OpenClaw trusts a browser that says it is
local, and would skip the approval on the screen.

## Proxmox VE

On the Proxmox host, with the amd64 image unpacked there:

```bash
qm create 900 --name netclaw --memory 4096 --cores 4 --cpu host --machine q35 --bios ovmf \
  --net0 virtio,bridge=vmbr0 --ostype l26 --vga std --rng0 source=/dev/urandom
qm set 900 --efidisk0 local-lvm:1,efitype=4m,pre-enrolled-keys=0
qm set 900 --virtio0 local-lvm:0,import-from=$PWD/netclaw.img
qm set 900 --boot order=virtio0
qm start 900
```

`pre-enrolled-keys=0` keeps Secure Boot off. Use the **Console** tab for the menu.

## Test images from GitHub

On GitHub, open **Actions → ci → Run workflow**, choose the branch, and select *Only build, and keep the
images*. After about 10 minutes, the run's page has these files for 7 days. You must be signed in to GitHub:

| File | For |
|---|---|
| `netclaw-rpi5-test-image` | Raspberry Pi 5 |
| `netclaw-generic-test-image` | Virtual machine on a Mac with Apple silicon, or another arm64 computer |
| `netclaw-generic-x86-test-image` | Virtual machine on an Intel or AMD computer, or Proxmox VE |

Each is a `.zip` with the `.img.zst` file and its recovery passphrase. **These images are only for trying
things out.** They are signed with keys that are thrown away, so they can never be updated, and everyone who
can see the repository can read their recovery passphrase.

## Differences from a Pi 5

Updates and rollback work the same way, through systemd-boot instead of the Pi's `tryboot`. Not
available in a virtual machine: the tamper input, the Pi's Wi-Fi, and its serial connector. USB console
cables work if you pass them through to the machine.
