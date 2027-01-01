#!/usr/bin/env bash
# Check what can be checked about a Pi 5 image without a Pi 5.
set -euo pipefail
OUT=${1:?usage: check-rpi5-image.sh BUILD_OUT}
IMAGE=$(echo "$OUT"/netclaw-rpi5-*.img)
fail() { echo "FAIL  $*" >&2; exit 1; }
pass() { echo "PASS  $*"; }
start() { sfdisk -J "$IMAGE" | python3 -c 'import json,sys; print(next(p["start"]*512 for p in json.load(sys.stdin)["partitiontable"]["partitions"] if p["name"]==sys.argv[1]))' "$1"; }

boot=$IMAGE@@$(start NC_BOOT_A)
[ "$(mtype -i "$IMAGE@@$(start NC_CONFIG)" ::/autoboot.txt | tr -d '\r')" = "$(printf '[all]\ntryboot_a_b=1\nboot_partition=2\n[tryboot]\nboot_partition=3')" ] || fail "autoboot.txt"
pass "autoboot.txt selects partition 2, and 3 for a trial"
for file in config.txt cmdline.txt kernel.img initramfs.img bcm2712-rpi-5-b.dtb overlays/vc4-kms-v3d-pi5.dtbo overlays/overlay_map.dtb; do
  mdir -i "$boot" "::/$file" >/dev/null 2>&1 || fail "$file is missing from the boot partition"
done
pass "firmware, device tree, kernel and initramfs are present"
cmdline=$(mtype -i "$boot" ::/cmdline.txt)
[ "$(wc -l <<<"$cmdline")" = 1 ] && [[ $cmdline != *@* ]] || fail "cmdline.txt: $cmdline"
value() { grep -oE "$1=[^ ]+" <<<"$cmdline" | cut -d= -f2; }
temporary=$(mktemp -d)
trap 'rm -rf "${temporary:?}"' EXIT
dd if="$IMAGE" of="$temporary/root" bs=1M skip=$(($(start NC_ROOT_A) / 1048576)) count=5120 conv=sparse status=none
/usr/sbin/veritysetup verify "$temporary/root" "$temporary/root" "$(value netclaw.roothash)" --hash-offset="$(value netclaw.hashoffset)" || fail "root hash"
pass "root filesystem matches the hash on the kernel command line"
mcopy -i "$boot" ::/initramfs.img "$temporary/initramfs"
listing=$(lsinitramfs "$temporary/initramfs")
for file in sbin/dmsetup rules.d/55-dm.rules netclaw/veritysetup netclaw/mkfs.ext4 netclaw/sfdisk netclaw/cmp netclaw/chown scripts/local-top/netclaw scripts/local-bottom/netclaw; do
  grep -q "$file\$" <<<"$listing" || fail "$file is missing from the initramfs"
done
pass "initramfs holds the appliance's boot scripts and tools"
