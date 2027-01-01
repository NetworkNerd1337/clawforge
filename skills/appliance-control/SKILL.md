---
name: appliance-control
description: "Check for appliance updates, ask for a different profile, and report appliance status. Use when the user asks to update the appliance, upgrade NetClaw, switch profile, or see which skills are loaded. A person must approve every change on the appliance's own screen."
version: 1.0.0
user-invocable: true
netclaw-capabilities: [exec, appliance.request]
metadata:
  { "openclaw": { "requires": { "bins": ["python3"] } } }
---

# Appliance control

You can ask for a change. You cannot approve one, and there is no command that does.
Never say that an update or a profile is installed because you asked for it.

## See the current state

```bash
cat /run/netclaw/status/profile.json
```

This lists the profile, the admitted skills, and skills that were refused or missing.

## Ask for something

```bash
python3 {baseDir}/request.py update-check
python3 {baseDir}/request.py profile-request network-engineering
```

The command prints the answer from the system:

| `state` | What to tell the user |
|---|---|
| `current` | The appliance already runs the newest version. |
| `waiting-for-approval` | Give the version or profile. Ask the user to go to the appliance's screen and choose **Update** or **Change profile**. |
| `refused` | Give the `reason`. Do not retry with different wording. |

An approved update restarts the appliance, so this conversation will disconnect. If the
new version does not work, the appliance returns to the old one by itself.
