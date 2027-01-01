# Profiles and skills

A **skill** is a folder with instructions for the agent, and sometimes scripts. A **profile** chooses which
skills and tool servers the agent has, and how much they may do.

## Included profiles

| Profile | Contents |
|---|---|
| `minimal` | pyATS for Cisco devices, subnet calculation, the GAIT session log |
| `network-engineering` | All of that, and multivendor access, Junos, NetBox, NVD vulnerability lookup, and USB console cables |

## Add a profile

Copy `profiles/minimal.json`, change it, and build:

```json
{
  "name": "data-center",
  "description": "Shown to people who choose a profile.",
  "components": ["pyats", "gait", "netbox"],
  "skills": ["appliance-control", "pyats-network", "netbox-reconcile"],
  "mcp_servers": ["pyats-mcp", "gait-mcp", "netbox-mcp"],
  "capabilities": ["appliance.request", "exec", "net.outbound"],
  "system_packages": []
}
```

| Field | Meaning |
|---|---|
| `name` | Must be the file's name |
| `components` | NetClaw's own names. List them with `scripts/install.sh --list` in NetClaw. |
| `skills` | A list, or `"*"` for every skill in the image |
| `mcp_servers` | Tool servers that start with the agent. Each one uses memory. |
| `remote_mcp` | Servers by https address: `{"name": {"url": "https://…"}}` |
| `capabilities` | The most that this profile's skills may ask for. See [Security](SECURITY.md#capabilities). |
| `system_packages` | Debian packages the skills need |
| `bundled_skills` | Skills that come with OpenClaw itself. Normally none. |
| `openclaw` | May set `channels`, `messages`, `session` and `cron` in OpenClaw's configuration |

`components` and `system_packages` of **all** profiles are installed when the image is built, because the
root filesystem is read-only. So a profile that needs a new component also needs a new image.

To switch a running appliance, choose **Change profile** on the screen. The agent can ask for a switch.

## Write a skill

```
skills/my-skill/
├── SKILL.md
└── check.py
```

```markdown
---
name: my-skill
description: "What it does, and when the agent should use it."
version: 1.0.0
user-invocable: true
netclaw-capabilities: [exec, net.outbound]
---

# My skill

Run `python3 {baseDir}/check.py <device>` and explain the result.
```

`name` must be the folder's name. Ask only for the capabilities it needs. Then put the folder in `skills/`,
add its name to a profile, and build. The build signs it.

A skill that changes devices should say so, and tell the agent to ask the user first.

## Add skills without a new image

```bash
python3 tools/clawforge.py catalog my-skills/ catalog/ --key keys/skill.key
```

Serve `catalog/` from a web server and set `catalog_url` to it. At the next start, the appliance fetches
the skills that its profile names and the image lacks. A skill from the catalog passes the same checks as
any other, and the newer signature wins if both have it.

The profile itself is in the image. To add catalog skills to an existing appliance, its profile must already
name them.

## When a skill is missing

Choose **Audit log** on the screen, or ask the agent which skills are loaded. Reasons that you can see:

| Reason | Meaning |
|---|---|
| `unsigned` | No signature files in the folder |
| `signature does not match a trusted key` | Signed with a key that this image does not know |
| `expired` | Signatures last two years. Install a newer image or catalog. |
| `content does not match the signature` | Something changed after signing |
| `capability not allowed by profile` | The skill asks for more than the profile allows |
| `not found` | Not in the image, and not in the catalog |
