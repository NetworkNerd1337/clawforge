#!/usr/bin/env python3
"""Fail the build if NetClaw's readiness report shows a broken component.

Servers that only lack credentials are fine: the owner adds those at setup. NetClaw
reports the NVD server as failed when its API key is missing, so that one case is
listed here. Remove it when upstream reports it as configuration_required.
"""
import json
import sys
from pathlib import Path

NEEDS_KEY = {"nvd-cve-mcp"}
reports = sorted(Path(sys.argv[1]).glob("logs/install/run-*/readiness.json"))
if not reports:
    sys.exit("The NetClaw installer stopped before its readiness report")
broken = []
for component in json.loads(reports[-1].read_text())["components"]:
    if component["installation"] != "recorded":
        broken.append(component["component"])
    for server in component["servers"]:
        discovery = server["discovery"]
        state = discovery["status"]
        print(f"  {server['server']}: {state} {discovery.get('tool_count', discovery.get('reason', ''))}")
        if state not in ("verified", "configuration_required") and server["server"] not in NEEDS_KEY:
            broken.append(server["server"])
if broken:
    sys.exit("Unusable NetClaw components: " + ", ".join(broken))
