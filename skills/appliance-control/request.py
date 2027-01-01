#!/usr/bin/env python3
"""Send one request to the appliance and print the answer."""
import json
import os
import sys
import time
import uuid

REQUESTS, ANSWER = "/run/netclaw/requests", "/run/netclaw/status/request.json"


def main():
    args = sys.argv[1:]
    if args == ["update-check"]:
        request = {"action": "update-check"}
    elif len(args) == 2 and args[0] == "profile-request":
        request = {"action": "profile-request", "profile": args[1]}
    else:
        sys.exit("usage: request.py update-check | profile-request NAME")
    before = os.stat(ANSWER).st_mtime_ns if os.path.exists(ANSWER) else 0
    # One small write: the system sees either an empty file, which it refuses, or all of it.
    fd = os.open(f"{REQUESTS}/.{uuid.uuid4().hex}", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    os.write(fd, json.dumps(request).encode())
    os.close(fd)
    for _ in range(90):
        if os.path.exists(ANSWER) and os.stat(ANSWER).st_mtime_ns != before:
            with open(ANSWER) as stream:
                print(stream.read())
            return
        time.sleep(1)
    sys.exit("The appliance did not answer in time.")


if __name__ == "__main__":
    main()
