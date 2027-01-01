"""Requests from the agent.

The agent may ask; it can never approve. A request names one action from a fixed
list and nothing else. In particular it cannot supply a URL. Updates and profile
changes wait for a person at the appliance's own screen (see console.py).
"""
import json
import os
import stat

from . import setup, update
from .common import RUN, STATE, ApplianceError, audit, read_json, safe_name, write_json

REQUESTS, STATUS = RUN / "requests", RUN / "status"
PROFILE_PENDING = STATE / "profile-pending.json"
LIMIT = 4096


def read_request(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            raise ApplianceError("not a small regular file")
        request = json.loads(stream.read(LIMIT))
    if not isinstance(request, dict):
        raise ApplianceError("not a JSON object")
    return request


def handle(request):
    action = request.get("action")
    if action == "update-check" and set(request) == {"action"}:
        source = read_json(setup.SETTINGS).get("update_url")
        if not source:
            raise ApplianceError("no update source is configured")
        manifest = update.check(source)
        if not update.newer(manifest):
            update.PENDING.unlink(missing_ok=True)
            return {"state": "current"}
        write_json(update.PENDING, {"version": manifest["version"], "source": source})
        return {"state": "waiting-for-approval", "version": manifest["version"],
                "approve": "A person must approve this on the appliance's own screen."}
    if action == "profile-request" and set(request) == {"action", "profile"}:
        name = safe_name(request["profile"], "profile")
        if name not in setup.profiles():
            raise ApplianceError("no such profile")
        write_json(PROFILE_PENDING, {"profile": name})
        return {"state": "waiting-for-approval", "profile": name,
                "approve": "A person must approve this on the appliance's own screen."}
    raise ApplianceError("unknown request")


def process():
    for path in sorted(REQUESTS.iterdir())[:20]:
        request = None
        try:
            request = read_request(path)
            result = handle(request)
            audit("agent.request", "recorded", action=request["action"], state=result["state"])
        except (ApplianceError, OSError, ValueError, KeyError, TypeError) as error:
            result = {"state": "refused", "reason": str(error)[:200]}
            audit("agent.request", "deny", reason=result["reason"])
        finally:
            try:
                path.unlink()
            except IsADirectoryError:
                path.rename(RUN / f"rejected-{os.getpid()}-{path.name[:32]}")
        write_json(STATUS / "request.json", result, 0o644)
