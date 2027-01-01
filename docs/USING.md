# Using the appliance

You talk to the agent in a browser. You control the appliance on its own screen. The agent cannot do
what is on the screen's menu.

## The screen

```
  NetClaw appliance  version 202701011802  NetClaw 816931cebcba
  Agent: ready   Profile: network-engineering   Provider: anthropic
  Open: https://10.0.0.5:18789/
  Certificate SHA-256: 4F:15:24:…
```

| Choice | What it does |
|---|---|
| 1 Show access token | Shows the token after you type `SHOW`, then clears the screen |
| 2 Approve a browser | Lists waiting browsers and lets one in |
| 3 Update | Installs a requested or available update, after you type `UPDATE` |
| 4 Update from USB stick | The same, from a stick with the name `NC_UPDATE` |
| 5 Change profile | Switches the profile, after you type `APPLY` |
| 6 Change model provider and settings | Asks the setup questions again |
| 7 Audit log | Checks the log's chain and shows the last 12 records |
| 8 Restart or power off | Use this before you pull the plug |
| 9 Wipe this appliance | Destroys all keys and data, after you type `ZEROIZE` |

Press Enter to refresh. **Ctrl+C** leaves a question. `Agent: active` means that the agent is still
starting. `Agent: ready` means that it answers.

If the agent asked for something, the screen shows `WAITING FOR APPROVAL`.

## In the browser

Ask in plain words. What the agent can do depends on the profile. For example:

- "Which devices are in my testbed, and can you reach them?"
- "Check BGP on r1 and explain anything unusual."
- "Split 10.20.0.0/22 into networks for 50 hosts each."
- "Is there a known vulnerability for IOS XE 17.9.4?"
- "Show the prompt on the console cable at /dev/ttyUSB0." (network-engineering)
- "Is there an update for this appliance?"

For the last one, the agent can check and can ask. You approve on the screen.

**The agent can run commands and reach your network with the credentials you gave it.** Give it accounts
that can only read until you trust a workflow.

## Two records

- **GAIT**, NetClaw's own session log, holds what the agent did in a conversation.
- **The appliance's audit log** holds which skills were admitted or refused and why, profile changes,
  requests from the agent, approvals, updates and rollbacks. Each record holds the hash of the one before.

## Backups

The appliance has no backup function. Keep your setup file and testbed somewhere safe. With those and the
image, you can build the same appliance again. The agent's memory and logs are on the data partition only.
