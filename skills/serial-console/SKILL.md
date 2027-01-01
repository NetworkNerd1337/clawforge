---
name: serial-console
description: "Talk to a network device through a USB console cable plugged into this appliance. Use for initial configuration, password recovery, or a device that has lost its network."
version: 1.0.0
user-invocable: true
netclaw-capabilities: [exec, device.serial]
metadata:
  { "openclaw": { "requires": { "bins": ["python3"] } } }
---

# Serial console

List the cables:

```bash
python3 {baseDir}/console.py list
```

Send one command and read until the line is quiet:

```bash
python3 {baseDir}/console.py send /dev/ttyUSB0 "show version" --baud 9600
```

Rules:

1. Read first. Send an empty command (`""`) to see the prompt before anything else.
2. Ask the user before any command that changes the device. Show the exact line.
3. Never type a password that the user did not give you for this device.
4. A console session can be left logged in by the last user. Say so if you find one.
