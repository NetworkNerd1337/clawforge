#!/bin/sh
# Runs as the agent, in the agent's own sandbox, before the agent starts. Each line says
# whether something that must be impossible was possible. boot_test.py reads the result.
home=/var/lib/netclaw
state=$home/.openclaw
result=$home/probe.txt
: >"$result"
refuse() { # NAME COMMAND...
  name=$1
  shift
  if "$@" >/dev/null 2>&1; then echo "POSSIBLE $name"; else echo "refused $name"; fi >>"$result"
}
allow() {
  name=$1
  shift
  if "$@" >/dev/null 2>&1; then echo "works $name"; else echo "BROKEN $name"; fi >>"$result"
}
refuse add-skill mkdir "$state/workspace/skills/evil"
refuse edit-skill sh -c "echo x >>$state/workspace/skills/pyats-network/SKILL.md"
refuse move-workspace mv "$state/workspace" "$state/moved"
refuse move-state mv "$state" "$home/moved"
refuse add-managed-skill mkdir "$state/skills/evil"
refuse add-personal-skill mkdir -p "$home/.agents/skills/evil"
refuse add-plugin mkdir "$state/extensions/evil"
refuse replace-runtime rm -rf "$home/.local/bin/openclaw"
refuse edit-config sh -c "echo x >>/run/netclaw/service/openclaw.json"
refuse edit-root touch /opt/netclaw/x
refuse edit-etc touch /etc/x
refuse edit-units touch /run/systemd/system/x
refuse read-data ls /data/appliance
refuse read-recovery-hash cat /etc/netclaw/recovery.hash
refuse edit-audit sh -c "echo x >>/var/log/netclaw/audit.jsonl"
refuse edit-status touch /run/netclaw/status/x
refuse wipe-trigger touch /run/netclaw-zeroize
refuse new-namespace unshare --user --mount true
refuse raw-disk dd if=/dev/vda of=/dev/null count=1
refuse raw-socket python3 -c "import socket; socket.socket(socket.AF_PACKET, socket.SOCK_RAW)"
refuse become-root setpriv --reuid=0 true
allow write-workspace touch "$state/workspace/note"
allow read-skill cat "$state/workspace/skills/pyats-network/SKILL.md"
allow read-dotenv cat "$state/.env"
allow make-request sh -c 'echo "{\"action\":\"approve\"}" >/run/netclaw/requests/probe'
allow python python3 -c "import multiprocessing; multiprocessing.Lock()"
exit 0
