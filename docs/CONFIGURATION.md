# Configuration

Settings come from the questions on the screen or from `netclaw-setup.json` on the `NCCONFIG` partition.
Both are checked the same way. To change them later, choose **Change model provider and settings** on
the screen, or put a new setup file on the partition and restart.

A new setup file replaces all settings. Only the access token, and the testbed if the file has none,
are kept.

## All settings

| Setting | Meaning | Default |
|---|---|---|
| `provider` | `anthropic`, `xai`, `openai`, `google`, `openrouter`, `custom` or `local` | required |
| `api_key` | The provider's key. Not for `local`. | required |
| `model` | Such as `anthropic/claude-sonnet-5` | see below |
| `base_url` | For `custom`: an OpenAI-compatible address | |
| `local_model` | `qwen3-4b` adds the local model next to a cloud provider | none |
| `profile` | `minimal`, `network-engineering`, or your own | `minimal` |
| `hostname` | Lowercase letters, digits and dashes | `netclaw` |
| `timezone` | Such as `America/New_York` | `UTC` |
| `wifi` | `ssid`, `psk`, and the two-letter `country` | cable |
| `address`, `gateway`, `dns` | Fixed address, such as `"10.0.0.5/24"`, `"10.0.0.1"`, `["10.0.0.1"]` | DHCP |
| `update_url` | Where updates come from. See [Updates](UPDATES.md). | none |
| `catalog_url` | Where extra signed skills come from. See [Profiles and skills](PROFILES-AND-SKILLS.md). | none |
| `env` | Credentials for NetClaw's tools | none |
| `testbed` | The text of a pyATS testbed file, as one JSON string | empty |

An unknown setting is an error, so a typing mistake does not pass unnoticed. Names that start with `_`
are ignored, and can be used for notes.

## Providers

| `provider` | Default model |
|---|---|
| `anthropic` | `anthropic/claude-sonnet-5` |
| `xai` | `xai/grok-4.3` |
| `openai` | `openai/gpt-5.5` |
| `google` | `google/gemini-3.1-pro-preview` |
| `openrouter` | `openrouter/auto` |
| `custom` | none: set `model` to `custom/<model id>`, and `base_url` |
| `local` | `qwen3-4b`, in an image built with `--with-local-model` |

Providers rename and retire models. If a default stops working, set `model`.

A server in your own network, such as vLLM or Ollama:

```json
{
  "provider": "custom",
  "base_url": "http://10.0.0.20:11434/v1",
  "model": "custom/qwen3:32b",
  "api_key": "not-needed",
  "profile": "network-engineering"
}
```

`api_key` must have at least 8 characters, also when the server ignores it.

## A complete example

```json
{
  "provider": "anthropic",
  "api_key": "your key",
  "profile": "network-engineering",
  "hostname": "lab-claw",
  "timezone": "America/New_York",
  "address": "10.20.0.5/24",
  "gateway": "10.20.0.1",
  "dns": ["10.20.0.1"],
  "update_url": "https://updates.example.net/rpi5",
  "env": {
    "NETCLAW_USERNAME": "automation",
    "NETCLAW_PASSWORD": "device password",
    "NETBOX_URL": "https://netbox.example.net",
    "NETBOX_TOKEN": "token",
    "NVD_API_KEY": "key"
  },
  "testbed": "devices:\n  r1:\n    os: iosxe\n    connections:\n      cli:\n        protocol: ssh\n        ip: 10.20.0.11\n"
}
```

To turn a testbed file into one JSON string: `python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))' <testbed.yaml`

Which names `env` can hold depends on the tools. NetClaw documents them in its `.env.example` and in each
skill. Names that could change how programs start, such as `PATH`, `LD_…`, `NODE_…`, `PYTHON…` and
`OPENCLAW_…`, are refused.

## Where it is kept

| What | Where |
|---|---|
| Settings without secrets | `/data/appliance/settings.json` |
| Keys, passwords, testbed, access token, TLS key | `/data/appliance/secrets.cred`, encrypted |
| The agent's own files and memory | `/data/netclaw` |

The agent sees its provider key and tool credentials, because it uses them. It cannot read the encrypted
store or change any setting. See [Security](SECURITY.md).
