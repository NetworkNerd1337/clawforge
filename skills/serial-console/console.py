#!/usr/bin/env python3
"""List USB serial adapters, or send one line and print the reply."""
import argparse
import sys
import time

import serial
from serial.tools import list_ports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    send = actions.add_parser("send")
    send.add_argument("port")
    send.add_argument("line")
    send.add_argument("--baud", type=int, default=9600)
    send.add_argument("--quiet-seconds", type=float, default=2.0)
    send.add_argument("--max-seconds", type=float, default=60.0)
    args = parser.parse_args()
    if args.action == "list":
        for port in list_ports.comports():
            print(f"{port.device}\t{port.description}")
        return
    if not args.port.startswith(("/dev/ttyUSB", "/dev/ttyACM")):
        sys.exit("only USB console adapters are supported")
    if "\n" in args.line or "\r" in args.line:
        sys.exit("send one line at a time")
    with serial.Serial(args.port, args.baud, timeout=0.2, write_timeout=5) as port:
        port.write(args.line.encode() + b"\r")
        last = start = time.monotonic()
        while time.monotonic() - last < args.quiet_seconds and time.monotonic() - start < args.max_seconds:
            data = port.read(4096)
            if data:
                last = time.monotonic()
                sys.stdout.write(data.decode(errors="replace"))
                sys.stdout.flush()


if __name__ == "__main__":
    main()
