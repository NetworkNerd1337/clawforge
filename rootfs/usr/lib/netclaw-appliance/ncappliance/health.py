"""Decide whether this boot works, and commit or roll back a trial slot."""
import http.client
import json
import ssl
import time

from . import setup, slots, update
from .common import GATEWAY_PORT, ApplianceError, kernel_args, log, run

WAIT = 420


def gateway_ready():
    # The certificate is the appliance's own; this only asks the local port.
    context = ssl._create_unverified_context()
    connection = http.client.HTTPSConnection("127.0.0.1", GATEWAY_PORT, timeout=5, context=context)
    try:
        connection.request("GET", "/readyz")
        response = connection.getresponse()
        return response.status == 200 and json.loads(response.read(65536)).get("ready") is True
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def active(unit):
    return run("systemctl", "is-active", "--quiet", unit, check=False).returncode == 0


def wait_healthy(limit=WAIT):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if not setup.configured():
            # Nothing to run yet. The setup screen being up is as healthy as it gets.
            if active("netclaw-console.service"):
                return True
        elif active("netclaw.service") and gateway_ready():
            return True
        time.sleep(3)
    return False


def boot_check():
    if "netclaw.recovery" in kernel_args():
        return
    try:
        log(f"started from slot {slots.running()}")
    except ApplianceError as error:
        log(f"{error}; skipping the slot check")
        return
    healthy = wait_healthy()
    log(f"boot is {'healthy' if healthy else 'NOT healthy'}: {update.finish_trial(healthy, 'agent was not ready in time')}")
