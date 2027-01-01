#!/usr/bin/env bash
# Build the NetClaw appliance: a verified read-only root, A/B slots and a signed
# update. Run as root on Debian or Ubuntu. See README.md.
set -Eeuo pipefail
shopt -s nullglob

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BOARD=rpi5 ARCH=arm64 OUT=$REPO/out KEYS=$REPO/keys DEV_CONSOLE=0 KEEP=0
VERSION=${VERSION:-$(date -u +%Y%m%d%H%M)}

usage() {
  cat <<'USAGE'
Usage: sudo ./build-appliance.sh [options]

  --board rpi5|generic   rpi5 (default), or generic for UEFI boards and QEMU
  --arch arm64|amd64     arm64 (default); amd64 is for testing with --board generic
  --out DIR              output directory (default: ./out)
  --keys DIR             signing keys from tools/clawforge.py keys (default: ./keys)
  --with-local-model     add llama.cpp for the optional local model
  --dev-console          also print boot messages on the serial port (testing only)
  --keep-work            keep the unpacked root filesystem after the build
  -h, --help             this text

Settings in config/build.env can be overridden from the environment, for example:
  sudo NETCLAW_COMMIT=<id> SNAPSHOT=20270101T000000Z ./build-appliance.sh
The recovery passphrase comes from RECOVERY_PASSPHRASE_FILE, or is generated.
USAGE
}

while [ $# -gt 0 ]; do
  case $1 in
    --board) BOARD=${2:?}; shift 2 ;;
    --arch) ARCH=${2:?}; shift 2 ;;
    --out) OUT=$(realpath -m "${2:?}"); shift 2 ;;
    --keys) KEYS=$(realpath -m "${2:?}"); shift 2 ;;
    --with-local-model) WITH_LOCAL_MODEL=1; shift ;;
    --dev-console) DEV_CONSOLE=1; shift ;;
    --keep-work) KEEP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
done
# shellcheck source=config/build.env
. "$REPO/config/build.env"

log() { printf '\n==> %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run as root"
case $BOARD/$ARCH in rpi5/arm64|generic/arm64|generic/amd64) ;; *) die "unsupported board and architecture: $BOARD/$ARCH" ;; esac
[[ $VERSION =~ ^[1-9][0-9]{0,14}$ ]] || die "VERSION must be a number"
for tool in debootstrap curl git openssl python3 mkfs.ext4 mkfs.vfat veritysetup sfdisk zstd mcopy dpkg-deb gpg; do
  command -v "$tool" >/dev/null || die "missing tool: $tool (see README.md for the package list)"
done
for purpose in skill update; do
  [ -f "$KEYS/$purpose.key" ] || die "no $purpose signing key in $KEYS. Create keys with: python3 tools/clawforge.py keys $KEYS"
done

WORK=$OUT/work
ROOTFS=$WORK/rootfs
[ ! -e "$WORK" ] || die "$WORK exists from an earlier run; remove it first"
mkdir -p "$WORK"

unmount_all() {
  local point
  for point in dev/pts dev/shm dev proc sys run tmp; do
    if mountpoint -q "$ROOTFS/$point"; then umount "$ROOTFS/$point" || umount -l "$ROOTFS/$point"; fi
  done
}
finish() {
  local code=$?
  unmount_all
  # Never delete through a mount that could not be released.
  if [ "$KEEP" = 0 ] && ! grep -q " $WORK/" /proc/mounts; then
    rm -rf --one-file-system "${OUT:?}/work"
  fi
  exit "$code"
}
trap finish EXIT
trap 'echo "error: failed at line $LINENO" >&2' ERR

mount_all() {
  mount -t proc proc "$ROOTFS/proc"
  mount -t sysfs -o ro sysfs "$ROOTFS/sys"
  mount --bind /dev "$ROOTFS/dev"
  mount --bind /dev/pts "$ROOTFS/dev/pts"
  # pyATS imports multiprocessing locks, which need a writable /dev/shm.
  mount -t tmpfs -o mode=1777 tmpfs "$ROOTFS/dev/shm"
  mount -t tmpfs tmpfs "$ROOTFS/run"
  mount -t tmpfs -o mode=1777 tmpfs "$ROOTFS/tmp"
}
# Proxy settings pass through, so the build works behind a corporate proxy.
PROXY_ENV=()
for name in http_proxy https_proxy no_proxy HTTP_PROXY HTTPS_PROXY NO_PROXY; do
  [ -z "${!name:-}" ] || PROXY_ENV+=("$name=${!name}")
done
# INITRD=No stops the kernel package from building an initramfs; collect_boot makes
# the real one when the appliance's own hooks are in place.
in_root() {
  env -i INITRD=No HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8 DEBIAN_FRONTEND=noninteractive \
    SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH" "${PROXY_ENV[@]}" chroot "${ROOTFS:?}" "$@"
}
apt_install() { in_root apt-get -qq -y -o Dpkg::Use-Pty=0 -o Dpkg::Options::=--force-confold install --no-install-recommends "$@" >/dev/null; }
fetch() { curl -fsSL --retry 3 --proto '=https' "$1" -o "$2"; }
package_list() { sed -e 's/#.*//' -e '/^[[:space:]]*$/d' "$@"; }

# --- sources -----------------------------------------------------------------

fetch_sources() {
  log "Fetching NetClaw"
  git init -q "$WORK/netclaw"
  git -C "$WORK/netclaw" fetch -q --depth 1 "$NETCLAW_REPO" "${NETCLAW_COMMIT:-refs/heads/$NETCLAW_BRANCH}"
  git -C "$WORK/netclaw" checkout -q --detach FETCH_HEAD
  NETCLAW_COMMIT=$(git -C "$WORK/netclaw" rev-parse HEAD)
  # File dates follow the source, not the build clock.
  SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git -C "$WORK/netclaw" log -1 --format=%ct)}
  export SOURCE_DATE_EPOCH
  log "NetClaw commit: $NETCLAW_COMMIT"

  log "Fetching Node.js $NODE_VERSION"
  local node_arch=$ARCH checksum=NODE_SHA256_$ARCH
  [ "$ARCH" = arm64 ] || node_arch=x64
  fetch "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-$node_arch.tar.xz" "$WORK/node.tar.xz"
  echo "${!checksum}  $WORK/node.tar.xz" | sha256sum -c --quiet
}

# --- base system -------------------------------------------------------------

build_base() {
  log "Installing base system ($SUITE, $ARCH)"
  local mirror=$MIRROR
  if [ -n "$SNAPSHOT" ]; then
    mirror=https://snapshot.debian.org/archive/debian/$SNAPSHOT
    SECURITY_MIRROR=https://snapshot.debian.org/archive/debian-security/$SNAPSHOT
  fi
  debootstrap --variant=minbase --arch="$ARCH" --include=ca-certificates "$SUITE" "$ROOTFS" "$mirror" >"$OUT/debootstrap.log" \
    || { tail -20 "$OUT/debootstrap.log" >&2; die "debootstrap failed"; }
  mount_all
  rm -f "${ROOTFS:?}/etc/resolv.conf"
  cp -L /etc/resolv.conf "$ROOTFS/etc/resolv.conf"
  if [ -n "${BUILD_CA_CERT:-}" ]; then
    # One or more PEM files, separated by colons, for a proxy that inspects TLS.
    local certificate number=0 certificates
    IFS=: read -ra certificates <<<"$BUILD_CA_CERT"
    for certificate in "${certificates[@]}"; do
      number=$((number + 1))
      cp "$certificate" "$ROOTFS/usr/local/share/ca-certificates/build-proxy-$number.crt"
    done
    in_root update-ca-certificates >/dev/null 2>&1
  fi
  {
    echo "deb $mirror $SUITE $COMPONENTS"
    echo "deb $mirror $SUITE-updates $COMPONENTS"
    [ -z "$SECURITY_MIRROR" ] || echo "deb $SECURITY_MIRROR $SUITE-security $COMPONENTS"
  } >"$ROOTFS/etc/apt/sources.list"
  rm -f "${ROOTFS:?}"/etc/apt/sources.list.d/*
  local check=true
  [ -z "$SNAPSHOT" ] || check=false
  printf 'Acquire::Check-Valid-Until "%s";\nAcquire::Retries "3";\nAPT::Install-Recommends "false";\n' "$check" \
    >"$ROOTFS/etc/apt/apt.conf.d/90build"
  # Services must not start inside the build.
  printf '#!/bin/sh\nexit 101\n' >"$ROOTFS/usr/sbin/policy-rc.d"
  chmod 755 "$ROOTFS/usr/sbin/policy-rc.d"

  if [ "$BOARD" = rpi5 ]; then
    log "Adding the Raspberry Pi archive"
    fetch "$RPI_MIRROR/$RPI_KEYRING_DEB" "$WORK/rpi-keyring.deb"
    dpkg-deb -x "$WORK/rpi-keyring.deb" "$WORK/rpi-keyring"
    local keyring
    keyring=$(find "$WORK/rpi-keyring/usr/share/keyrings" -type f \( -name '*.gpg' -o -name '*.pgp' \) | sort | head -1)
    [ -n "$keyring" ] || die "the Raspberry Pi keyring package holds no keyring"
    gpg --batch --quiet --homedir "$(mktemp -d -p "$WORK")" --show-keys --with-colons "$keyring" \
      | grep -q "^fpr:*$RPI_KEY_FINGERPRINT:" || die "unexpected Raspberry Pi archive key"
    install -m 644 "$keyring" "$ROOTFS/usr/share/keyrings/raspberrypi-archive.gpg"
    echo "deb [signed-by=/usr/share/keyrings/raspberrypi-archive.gpg] $RPI_MIRROR $SUITE main" \
      >"$ROOTFS/etc/apt/sources.list.d/raspberrypi.list"
    # Only the kernel and firmware come from there. Everything else stays Debian's.
    cat >"$ROOTFS/etc/apt/preferences.d/raspberrypi" <<'PIN'
Package: *
Pin: origin archive.raspberrypi.com
Pin-Priority: 1

Package: linux-image-rpi-2712 linux-image-*-rpi-2712 linux-base* firmware-brcm80211
Pin: origin archive.raspberrypi.com
Pin-Priority: 990
PIN
  fi
  in_root apt-get -qq update
  in_root apt-get -qq -y -o Dpkg::Use-Pty=0 upgrade >/dev/null

  log "Installing packages"
  local packages lists=("$REPO/config/packages.txt" "$REPO/board/$BOARD/packages.txt")
  [ ! -f "$REPO/board/$BOARD/packages-$ARCH.txt" ] || lists+=("$REPO/board/$BOARD/packages-$ARCH.txt")
  mapfile -t packages < <(package_list "${lists[@]}"; python3 -c '
import json, sys
print("\n".join(sorted({n for p in sys.argv[1:] for n in json.load(open(p)).get("system_packages", [])})))' "$REPO"/profiles/*.json)
  [ -z "${KERNEL_PACKAGE:-}" ] || packages=("${packages[@]/#linux-image-*/$KERNEL_PACKAGE}")
  apt_install "${packages[@]}"
  mapfile -t BUILD_PACKAGES < <(package_list "$REPO/config/build-packages.txt")
  apt_install "${BUILD_PACKAGES[@]}"
}

# --- NetClaw -----------------------------------------------------------------

build_netclaw() {
  log "Installing Node.js and NetClaw"
  mkdir -p "$ROOTFS/opt/node" "$ROOTFS/opt/netclaw" "$ROOTFS/opt/netclaw-runtime" "$ROOTFS/opt/models" "$ROOTFS/data"
  tar -xJf "$WORK/node.tar.xz" -C "$ROOTFS/opt/node" --strip-components=1 --no-same-owner
  in_root groupadd --system --gid 900 netclaw
  in_root useradd --system --uid 900 --gid 900 --create-home --home-dir /var/lib/netclaw --shell /usr/sbin/nologin netclaw
  git -C "$WORK/netclaw" archive HEAD | tar -x -C "$ROOTFS/opt/netclaw"
  in_root chown -R netclaw:netclaw /opt/netclaw

  local components ca=()
  components=$(python3 -c '
import json, sys
print(" ".join(sorted({n for p in sys.argv[1:] for n in json.load(open(p))["components"]})))' "$REPO"/profiles/*.json)
  if [ -n "${BUILD_CA_CERT:-}" ]; then
    local bundle=/etc/ssl/certs/ca-certificates.crt
    ca=("NODE_EXTRA_CA_CERTS=$bundle" "REQUESTS_CA_BUNDLE=$bundle" "SSL_CERT_FILE=$bundle" "PIP_CERT=$bundle")
  fi
  write_proxy_files
  # NetClaw's own installer does the work, as its unprivileged user. Its exit code
  # also covers provider keys, which an image must not hold, so its readiness
  # report decides instead.
  log "NetClaw components: $components"
  env -i HOME=/var/lib/netclaw USER=netclaw LOGNAME=netclaw TERM=dumb LC_ALL=C.UTF-8 NETCLAW_RUNTIME=openclaw \
    PATH=/var/lib/netclaw/.local/bin:/opt/node/bin:/usr/bin:/bin COMPONENTS="$components" "${PROXY_ENV[@]}" "${ca[@]}" \
    "$(command -v chroot)" --userspec=netclaw:netclaw "$ROOTFS" /bin/bash -c '
      set -e
      cd /opt/netclaw
      mkdir -p -m 700 "$HOME/.openclaw"
      printf "{\"gateway\":{\"mode\":\"local\"}}\n" >"$HOME/.openclaw/openclaw.json"
      chmod 600 "$HOME/.openclaw/openclaw.json"
      python3 -I -S scripts/install-pinned-artifact.py uv --destination "$HOME/.local/bin"
      ./scripts/install.sh --components "$COMPONENTS" </dev/null || echo "installer exit code: $?"
    ' >"$OUT/netclaw-install.log" 2>&1 || { tail -40 "$OUT/netclaw-install.log" >&2; die "the NetClaw installer failed"; }
  python3 "$REPO/tools/check-netclaw.py" "$ROOTFS/var/lib/netclaw/.openclaw" \
    || { tail -40 "$OUT/netclaw-install.log" >&2; die "NetClaw is not usable"; }
  [ "$WITH_LOCAL_MODEL" != 1 ] || build_llama
}

# NetClaw's installer drops proxy variables from the environment before it runs package
# managers, so behind a proxy they need configuration files. add_appliance removes these.
write_proxy_files() {
  local proxy=${https_proxy:-${HTTPS_PROXY:-}} home=$ROOTFS/var/lib/netclaw bundle=/etc/ssl/certs/ca-certificates.crt
  [ -n "$proxy" ] || return 0
  (
    umask 077
    mkdir -p "$home/.config/pip" "$home/.config/uv"
    printf 'proxy=%s\nhttps-proxy=%s\ncafile=%s\n' "$proxy" "$proxy" "$bundle" >"$home/.npmrc"
    printf '[global]\nproxy = %s\ncert = %s\n' "$proxy" "$bundle" >"$home/.config/pip/pip.conf"
    printf 'https-proxy = "%s"\nhttp-proxy = "%s"\n' "$proxy" "$proxy" >"$home/.config/uv/uv.toml"
    printf '[http]\n\tproxy = %s\n\tsslCAInfo = %s\n' "$proxy" "$bundle" >"$home/.gitconfig"
  )
  in_root chown -R netclaw:netclaw /var/lib/netclaw
}

build_llama() {
  log "Building llama.cpp $LLAMA_TAG"
  local source=$WORK/llama
  git init -q "$source"
  git -C "$source" fetch -q --depth 1 "$LLAMA_REPO" "refs/tags/$LLAMA_TAG"
  git -C "$source" checkout -q --detach FETCH_HEAD
  [ "$(git -C "$source" rev-parse HEAD)" = "$LLAMA_COMMIT" ] || die "the llama.cpp tag moved"
  apt_install cmake
  BUILD_PACKAGES+=(cmake)
  mkdir -p "$ROOTFS/tmp/llama"
  cp -r "$source/." "$ROOTFS/tmp/llama/"
  local cpu=()
  # Cortex-A76 on the Pi 5: the dot product instructions matter for speed.
  [ "$ARCH" != arm64 ] || cpu=(-DGGML_CPU_ARM_ARCH=armv8.2-a+dotprod+fp16)
  { in_root cmake -S /tmp/llama -B /tmp/llama/build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
      -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF "${cpu[@]}" \
      && in_root cmake --build /tmp/llama/build --target llama-server -j "$(nproc)"
  } >"$OUT/llama.log" 2>&1 || { tail -30 "$OUT/llama.log" >&2; die "llama.cpp did not build"; }
  install -D -m 755 "$ROOTFS/tmp/llama/build/bin/llama-server" "$ROOTFS/opt/llama/bin/llama-server"
}

# --- appliance layer -----------------------------------------------------------

add_appliance() {
  log "Adding the appliance layer"
  local home=${ROOTFS:?}/var/lib/netclaw
  # Leave out caches, logs and anything that looks like a used installation.
  rm -rf "${home:?}"/.cache "${home:?}"/.npm "${home:?}"/.npmrc "${home:?}"/.config "${home:?}"/.gitconfig "${home:?}"/.bash* "${home:?}"/.profile
  local state=${home:?}/.openclaw
  rm -rf "${state:?}"/logs "${state:?}"/state "${state:?}"/skill-deployment-backups "${state:?}"/pyats-artifacts \
    "${state:?}"/workspace/skills "${state:?}"/openclaw.json.before-*
  # Installed code moves to the verified root, out of the agent's writable home.
  mv "$home" "$ROOTFS/opt/netclaw-runtime/home"
  mkdir -p "$home"
  cp -r "$REPO/profiles" "$ROOTFS/opt/netclaw/"
  cp "$REPO/config/models.json" "$ROOTFS/opt/netclaw/models.json"
  cp -r "$REPO"/skills/* "$ROOTFS/opt/netclaw/workspace/skills/"
  mkdir -p "$ROOTFS/opt/netclaw/appliance-docs"
  cp "$REPO"/docs/*.md "$ROOTFS/opt/netclaw/appliance-docs/"
  python3 "$REPO/tools/clawforge.py" sign-skills "$ROOTFS/opt/netclaw/workspace/skills" --key "$KEYS/skill.key" --days "$SKILL_DAYS"

  cp -r "$REPO/rootfs/." "$ROOTFS/"
  find "$ROOTFS/usr/lib/netclaw-appliance" -name '*.pyc' -delete
  install -d -m 755 "$ROOTFS/etc/netclaw/trust"
  install -m 644 "$KEYS"/skill-*.pem "$KEYS"/update-*.pem "$ROOTFS/etc/netclaw/trust/"
  local passphrase=${RECOVERY_PASSPHRASE_FILE:-}
  if [ -z "$passphrase" ]; then
    passphrase=$OUT/recovery-passphrase.txt
    (umask 077; openssl rand -base64 18 >"$passphrase")
  fi
  python3 "$REPO/tools/clawforge.py" recovery-hash "$passphrase" >"$ROOTFS/etc/netclaw/recovery.hash"
  if [ -n "${ZEROIZE_GPIO:-}" ]; then
    [[ $ZEROIZE_GPIO =~ ^[0-9]+$ ]] || die "ZEROIZE_GPIO must be a GPIO number"
    printf 'GPIO_CHIP=%s\nGPIO_LINE=%s\n' "${ZEROIZE_GPIO_CHIP:-gpiochip0}" "$ZEROIZE_GPIO" >"$ROOTFS/etc/netclaw/zeroize-gpio.conf"
  fi
  python3 -c '
import json, sys
keys = ("version", "board", "arch", "suite", "snapshot", "netclaw_commit", "node", "build_epoch")
value = dict(zip(keys, sys.argv[1:]))
value["version"], value["build_epoch"] = int(value["version"]), int(value["build_epoch"])
print(json.dumps(value, indent=2))' "$VERSION" "$BOARD" "$ARCH" "$SUITE" "$SNAPSHOT" "$NETCLAW_COMMIT" "$NODE_VERSION" \
    "$SOURCE_DATE_EPOCH" | tee "$OUT/image.json" >"$ROOTFS/etc/netclaw/image.json"

  in_root chown -R root:root /opt /usr/lib/netclaw-appliance /usr/sbin/netclaw-appliance /etc/netclaw /etc/systemd \
    /etc/initramfs-tools /etc/nftables.conf /etc/sysctl.d
  # The agent reads and runs these trees, and nobody may change them.
  chmod -R a+rX,go-w "$ROOTFS/opt" "$ROOTFS/usr/lib/netclaw-appliance" "$ROOTFS/etc/netclaw"
  chmod 600 "$ROOTFS/etc/netclaw/recovery.hash"
}

lock_down() {
  log "Locking down"
  printf 'netclaw\n' >"$ROOTFS/etc/hostname"
  printf '127.0.0.1 localhost netclaw\n::1 localhost ip6-localhost\n' >"$ROOTFS/etc/hosts"
  printf 'LANG=C.UTF-8\n' >"$ROOTFS/etc/default/locale"
  ln -sf /usr/share/zoneinfo/UTC "$ROOTFS/etc/localtime"
  cat >"$ROOTFS/etc/fstab" <<'FSTAB'
# The initramfs mounts / (verified, read-only), /data, and overlays for /etc and /var.
tmpfs /tmp tmpfs nosuid,nodev,mode=1777,size=512M 0 0
FSTAB
  printf '[zram0]\nzram-size = min(ram / 2, 4096)\ncompression-algorithm = zstd\n' >"$ROOTFS/etc/systemd/zram-generator.conf"
  in_root usermod --password '!*' --shell /usr/sbin/nologin root
  in_root systemctl --quiet set-default multi-user.target
  in_root systemctl --quiet mask getty@.service getty.target serial-getty@.service console-getty.service container-getty@.service \
    autovt@.service emergency.service rescue.service emergency.target rescue.target debug-shell.service ctrl-alt-del.target \
    systemd-networkd-wait-online.service systemd-firstboot.service apt-daily.timer apt-daily-upgrade.timer
  in_root systemctl --quiet enable systemd-networkd.service systemd-resolved.service systemd-timesyncd.service nftables.service \
    netclaw-prepare.service netclaw.service netclaw-console.service netclaw-boot-check.service netclaw-broker.path \
    netclaw-recovery.service netclaw-zeroize.path netclaw-zeroize-gpio.service
  if [ "$BOARD" = rpi5 ]; then in_root systemctl --quiet disable wpa_supplicant.service; fi
  local unwanted
  for unwanted in openssh-server sudo; do
    # dpkg also knows packages that are only mentioned, so the exit code says nothing.
    if in_root dpkg-query -W -f '${db:Status-Status}' "$unwanted" 2>/dev/null | grep -qx installed; then
      die "$unwanted must not be in the image"
    fi
  done
}

collect_boot() {
  log "Building the initramfs"
  local version boot=$WORK/boot kernels=("$ROOTFS"/boot/vmlinuz-*)
  mkdir -p "$ROOTFS/etc/initramfs-tools/conf.d" "$boot"
  printf 'MODULES=most\nCOMPRESS=zstd\nRESUME=none\nFSTYPE=ext4\n' >"$ROOTFS/etc/initramfs-tools/conf.d/appliance"
  [ "${#kernels[@]}" = 1 ] || die "expected one kernel, found ${#kernels[@]}"
  version=${kernels[0]##*/vmlinuz-}
  in_root update-initramfs -c -k "$version" >"$OUT/initramfs.log" 2>&1 || { cat "$OUT/initramfs.log" >&2; die "no initramfs"; }
  cp "${kernels[0]}" "$boot/kernel.img"
  cp "$ROOTFS/boot/initrd.img-$version" "$boot/initramfs.img"
  if [ "$BOARD" = rpi5 ]; then
    local trees=$ROOTFS/usr/lib/linux-image-$version
    cp "$trees"/broadcom/bcm2712*.dtb "$boot/"
    cp -r "$trees/overlays" "$boot/overlays"
    cp "$REPO/board/rpi5/config.txt" "$REPO/board/rpi5/cmdline.txt" "$boot/"
  else
    local extra="" efi=BOOTX64.EFI loader=systemd-bootx64.efi
    [ "$ARCH" != arm64 ] || { efi=BOOTAA64.EFI; loader=systemd-bootaa64.efi; }
    if [ "$DEV_CONSOLE" = 1 ]; then
      extra="console=ttyS0 "
      [ "$ARCH" != arm64 ] || extra="console=ttyAMA0 "
    fi
    sed "s|@EXTRA@|$extra|" "$REPO/board/generic/entry.conf" >"$boot/entry.conf"
    install -D "$ROOTFS/usr/lib/systemd/boot/efi/$loader" "$WORK/esp/EFI/BOOT/$efi"
  fi
  echo "$version" >"$OUT/kernel-version.txt"
}

strip_root() {
  log "Removing build tools"
  in_root apt-get -qq -y purge "${BUILD_PACKAGES[@]}" >/dev/null
  in_root apt-get -qq -y autoremove --purge >/dev/null
  in_root apt-get clean
  # The package list is the record of what the image holds.
  in_root dpkg-query -W -f '${Package} ${Version}\n' >"$OUT/packages.txt"
  if [ -n "${BUILD_CA_CERT:-}" ]; then
    rm -f "${ROOTFS:?}"/usr/local/share/ca-certificates/build-proxy-*.crt
    in_root update-ca-certificates --fresh >/dev/null 2>&1
  fi
  # A read-only system cannot install packages, so apt has no use there.
  in_root dpkg --purge --force-depends --force-remove-essential --force-remove-protected apt >/dev/null 2>&1 || true
  unmount_all
  rm -rf "${ROOTFS:?}"/var/lib/apt "${ROOTFS:?}"/var/cache/* "${ROOTFS:?}"/etc/apt "${ROOTFS:?}"/boot/* \
    "${ROOTFS:?}"/var/log/* "${ROOTFS:?}"/var/lib/systemd/* "${ROOTFS:?}"/var/lib/dbus/machine-id \
    "${ROOTFS:?}"/usr/share/doc "${ROOTFS:?}"/usr/share/man "${ROOTFS:?}"/usr/share/info \
    "${ROOTFS:?}"/usr/share/lintian "${ROOTFS:?}"/usr/sbin/policy-rc.d
  rm -f "${ROOTFS:?}/etc/resolv.conf"
  ln -s /run/systemd/resolve/stub-resolv.conf "$ROOTFS/etc/resolv.conf"
  : >"$ROOTFS/etc/machine-id"
  local needed
  for needed in bin/python3 bin/zstd bin/openssl bin/git bin/systemd-creds sbin/mkfs.vfat sbin/nft sbin/veritysetup; do
    [ -x "$ROOTFS/usr/$needed" ] || die "cleanup removed $needed, which the appliance needs"
  done
  # One fixed date for everything newer than the source.
  find "$ROOTFS" -xdev -newermt "@$SOURCE_DATE_EPOCH" -print0 | xargs -0r touch --no-dereference --date="@$SOURCE_DATE_EPOCH"
}

# --- images --------------------------------------------------------------------

make_root_image() {
  log "Making the verified root image"
  local used size raw=$WORK/root.raw uuid=7e1c1a40-0c1a-4f0e-8e00-6e6574636c61
  used=$(du -sm "$ROOTFS" | cut -f1)
  size=$((used * 110 / 100 + 128)) # Room for ext4's own structures.
  mkfs.ext4 -q -F -d "$ROOTFS" -L NC_ROOT -U "$uuid" -E "hash_seed=$uuid,lazy_itable_init=0,root_owner=0:0" -m 0 \
    -O '^has_journal' -N "$(($(find "$ROOTFS" -xdev | wc -l) + 2000))" "$raw" "${size}M"
  HASH_OFFSET=$(stat -c %s "$raw")
  ROOTHASH=$(veritysetup format --hash-offset="$HASH_OFFSET" --uuid="$uuid" \
    --salt="$(printf %s "$VERSION" | sha256sum | cut -d' ' -f1)" "$raw" "$raw" | sed -n 's/^Root hash:[[:space:]]*//p')
  [[ $ROOTHASH =~ ^[0-9a-f]{64}$ ]] || die "veritysetup gave no root hash"
  [ "$(stat -c %s "$raw")" -le $((ROOT_MB * 1024 * 1024)) ] || die "the root image is larger than ROOT_MB=$ROOT_MB"
  veritysetup verify "$raw" "$raw" "$ROOTHASH" --hash-offset="$HASH_OFFSET"
}

make_update() {
  log "Making the signed update"
  local update=$OUT/update
  mkdir -p "$update"
  zstd -q -T0 -10 -f "$WORK/root.raw" -o "$update/root.img.zst"
  tar -C "$WORK/boot" --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$SOURCE_DATE_EPOCH" -cf "$update/boot.tar" .
  python3 "$REPO/tools/clawforge.py" manifest "$update" --key "$KEYS/update.key" --raw "$WORK/root.raw" --version "$VERSION" \
    --board "$BOARD" --arch "$ARCH" --roothash "$ROOTHASH" --hash-offset "$HASH_OFFSET" --netclaw-commit "$NETCLAW_COMMIT"
}

fat_image() { # FILE SIZE_MB LABEL SOURCE_DIR
  rm -f "$1"
  truncate -s "$2M" "$1"
  mkfs.vfat -F 32 -n "$3" "$1" >/dev/null
  mcopy -s -i "$1" "$4"/* ::/
}

fill_slot() { # DIRECTORY SLOT
  local file
  for file in "$1/cmdline.txt" "$1/entry.conf"; do
    [ ! -f "$file" ] || sed -i "s|@SLOT@|$2|g;s|@ROOTHASH@|$ROOTHASH|g;s|@HASHOFFSET@|$HASH_OFFSET|g" "$file"
  done
}

slot_text() { PYTHONPATH=$REPO/rootfs/usr/lib/netclaw-appliance python3 -Bc "from ncappliance import slots; print(slots.$1('a'), end='')"; }

make_disk_image() {
  log "Making the disk image"
  local image=$OUT/netclaw-$BOARD-$ARCH-$VERSION.img config=$WORK/config
  mkdir -p "$config"
  cp "$REPO/config/netclaw-setup.example.json" "$config/"
  if [ "$BOARD" = rpi5 ]; then
    slot_text autoboot_text >"$config/autoboot.txt"
    cp -r "$WORK/boot" "$WORK/boot-a"
    fill_slot "$WORK/boot-a" a
    fat_image "$WORK/boot-a.fat" "$BOOT_MB" NCBOOTA "$WORK/boot-a"
  else
    cp -r "$WORK/esp/." "$config/"
    mkdir -p "$config/slots" "$config/loader/entries"
    cp -r "$WORK/boot" "$config/slots/a"
    fill_slot "$config/slots/a" a
    cp "$config/slots/a/entry.conf" "$config/loader/entries/netclaw-a.conf"
    slot_text loader_text >"$config/loader/loader.conf"
  fi
  fat_image "$WORK/config.fat" "$CONFIG_MB" NCCONFIG "$config"

  # The same numbers on every board. The Pi firmware selects partitions 2 and 3.
  local basic=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7 first
  first=$basic
  [ "$BOARD" = rpi5 ] || first=C12A7328-F81F-11D2-BA4B-00A0C93EC93B
  rm -f "$image"
  truncate -s "$((CONFIG_MB + 2 * BOOT_MB + 2 * ROOT_MB + DATA_MB + 8))M" "$image"
  sfdisk --quiet "$image" <<TABLE
label: gpt
first-lba: 2048
size=${CONFIG_MB}M, type=$first, name=NC_CONFIG
size=${BOOT_MB}M, type=$basic, name=NC_BOOT_A
size=${BOOT_MB}M, type=$basic, name=NC_BOOT_B
size=${ROOT_MB}M, type=linux, name=NC_ROOT_A
size=${ROOT_MB}M, type=linux, name=NC_ROOT_B
type=linux, name=NC_DATA
TABLE
  local at=1
  dd if="$WORK/config.fat" of="$image" bs=1M seek="$at" conv=notrunc,sparse status=none
  at=$((at + CONFIG_MB))
  [ "$BOARD" != rpi5 ] || dd if="$WORK/boot-a.fat" of="$image" bs=1M seek="$at" conv=notrunc,sparse status=none
  at=$((at + 2 * BOOT_MB))
  dd if="$WORK/root.raw" of="$image" bs=1M seek="$at" conv=notrunc,sparse status=none
  log "Compressing"
  zstd -q -T0 -6 -f "$image" -o "$image.zst"
  tar -C "$ROOTFS" --sort=name --numeric-owner --xattrs -cf - . | zstd -q -T0 -3 -f -o "$OUT/rootfs-$BOARD-$ARCH-$VERSION.tar.zst"
  (cd "$OUT" && sha256sum -- *.zst update/* >SHA256SUMS)
}

fetch_sources
build_base
build_netclaw
add_appliance
lock_down
collect_boot
strip_root
make_root_image
make_update
make_disk_image
log "Done. Output is in $OUT"
ls -lh "$OUT" >&2
if [ -f "$OUT/recovery-passphrase.txt" ]; then
  echo "The recovery passphrase is in $OUT/recovery-passphrase.txt. Store it safely and delete the file." >&2
fi
