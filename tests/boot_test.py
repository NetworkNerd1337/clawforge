#!/usr/bin/env python3
"""Boot a generic image in QEMU and drive it from the outside.

    boot_test.py BUILD_OUT --work DIR [--good UPDATE_DIR [--probe]] [--broken UPDATE_DIR] [--shots DIR]

The appliance has no shell, so this test uses what a person would use: the setup file,
the network port, and the keyboard and screen. Results are read from the data partition
after the machine is off. Builds need --board generic --dev-console.
"""
import argparse
import functools
import http.client
import http.server
import json
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

KEYS = {" ": "spc", "\n": "ret", "-": "minus", ".": "dot", "/": "slash", ":": "shift-semicolon", "_": "shift-minus"}
FIRMWARE = {
    "amd64": (["/usr/share/OVMF/OVMF_CODE_4M.fd"], ["/usr/share/OVMF/OVMF_VARS_4M.fd"]),
    "arm64": (["/usr/share/AAVMF/AAVMF_CODE.no-secboot.fd", "/usr/share/AAVMF/AAVMF_CODE.fd"], ["/usr/share/AAVMF/AAVMF_VARS.fd"])}


def first(paths):
    return next(path for path in paths if Path(path).exists())


def say(text):
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


class Machine:
    def __init__(self, build, work, shots):
        self.info = json.loads((build / "image.json").read_text())
        self.work, self.shots, self.process = work, shots, None
        self.disk, self.vars = work / "disk.raw", work / "vars.fd"
        source = next(build.glob("netclaw-generic-*.img"))
        subprocess.run(["cp", "--sparse=always", source, self.disk], check=True)
        # A larger disk than the image, as on a real card.
        subprocess.run(["truncate", "-s", "16G", self.disk], check=True)
        shutil.copy(first(FIRMWARE[self.info["arch"]][1]), self.vars)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]

    def config_write(self, name, text):
        path = self.work / name
        path.write_text(text)
        subprocess.run(["mcopy", "-o", "-i", f"{self.disk}@@1M", path, f"::/{name}"], check=True)

    def config_read(self, name):
        found = subprocess.run(["mtype", "-i", f"{self.disk}@@1M", f"::/{name}"], capture_output=True, text=True)
        return found.stdout if found.returncode == 0 else None

    def start(self):
        code = first(FIRMWARE[self.info["arch"]][0])
        if self.info["arch"] == "amd64":
            command = ["qemu-system-x86_64", "-M", "q35", "-cpu", "max", "-vga", "std"]
        else:
            command = ["qemu-system-aarch64", "-M", "virt", "-cpu", "cortex-a76", "-device", "virtio-gpu-pci",
                       "-device", "qemu-xhci", "-device", "usb-kbd"]
        if Path("/dev/kvm").exists():
            command[command.index("-cpu") + 1] = "host"
            command += ["-enable-kvm"]
        else:
            command += ["-accel", "tcg,thread=multi"]
        self.monitor = self.work / "monitor.sock"
        self.monitor.unlink(missing_ok=True)
        command += ["-smp", "4", "-m", "4096", "-display", "none", "-monitor", f"unix:{self.monitor},server,nowait",
                    "-drive", f"if=pflash,format=raw,readonly=on,file={code}", "-drive", f"if=pflash,format=raw,file={self.vars}",
                    "-drive", f"if=virtio,format=raw,file={self.disk}", "-serial", f"file:{self.work / 'serial.log'}",
                    "-netdev", f"user,id=n,hostfwd=tcp:127.0.0.1:{self.port}-:18789", "-device", "virtio-net-pci,netdev=n",
                    "-device", "virtio-rng-pci"]
        self.process = subprocess.Popen(command)
        say("machine started")

    def command(self, text):
        with socket.socket(socket.AF_UNIX) as link:
            link.connect(str(self.monitor))
            link.settimeout(10)
            data = b""
            while b"(qemu)" not in data:
                data += link.recv(4096)
            link.sendall(text.encode() + b"\n")
            data = b""
            while b"(qemu)" not in data:
                data += link.recv(4096)

    def type(self, text):
        for letter in text + "\n":
            self.command("sendkey " + KEYS.get(letter, f"shift-{letter.lower()}" if letter.isupper() else letter))
            time.sleep(0.15)
        time.sleep(2)

    def shot(self, name):
        if self.shots:
            self.shots.mkdir(parents=True, exist_ok=True)
            self.command(f"screendump {self.shots / name}.ppm")

    def ready(self):
        link = http.client.HTTPSConnection("127.0.0.1", self.port, timeout=5, context=ssl._create_unverified_context())
        try:
            link.request("GET", "/readyz")
            return json.loads(link.getresponse().read()).get("ready") is True
        except (OSError, ValueError, http.client.HTTPException):
            return False
        finally:
            link.close()

    def wait(self, what, check, limit):
        start = time.monotonic()
        while time.monotonic() - start < limit:
            if self.process.poll() is not None:
                raise SystemExit("the machine stopped unexpectedly")
            if check():
                say(f"{what}: yes, after {time.monotonic() - start:.0f} s")
                return
            time.sleep(3)
        self.shot("failure")
        raise SystemExit(f"{what}: not within {limit} s")

    def boots(self):
        text = (self.work / "serial.log").read_text(errors="replace")
        return [part.split()[0] for part in text.split("started from slot ")[1:]]

    def stop(self):
        """Power off through the menu, so that everything is saved."""
        self.type("")
        self.type("8")
        self.type("o")
        try:
            self.process.wait(120)
        except subprocess.TimeoutExpired:
            self.shot("no-poweroff")
            self.process.kill()
            self.process.wait()
            raise SystemExit("the machine did not power off from the menu") from None
        say("machine is off")

    def data(self, path):
        table = json.loads(subprocess.run(["sfdisk", "-J", self.disk], check=True, capture_output=True).stdout)["partitiontable"]
        part = next(item for item in table["partitions"] if item["name"] == "NC_DATA")
        self.data_size = part["size"] * 512
        # A log with unfinished journal entries still reads, with -c.
        return subprocess.run(["debugfs", "-c", "-R", f"cat {path}", f"{self.disk}?offset={part['start'] * 512}"],
                              capture_output=True, text=True).stdout


def check(name, value):
    say(f"{'PASS' if value else 'FAIL'}  {name}")
    if not value:
        check.failed = True


check.failed = False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--good", type=Path)
    parser.add_argument("--broken", type=Path)
    parser.add_argument("--probe", action="store_true", help="the good update was made with --probe")
    parser.add_argument("--shots", type=Path)
    parser.add_argument("--limit", type=int, default=900)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    current = {"folder": args.work}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def translate_path(self, path):
            return str(current["folder"] / Path(path).name)

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    machine = Machine(args.build, args.work, args.shots)
    machine.config_write("netclaw-setup.json", json.dumps({
        "provider": "anthropic", "api_key": "sk-ant-not-a-real-key-0000", "profile": "network-engineering", "hostname": "lab-claw",
        "update_url": f"http://10.0.2.2:{server.server_port}"}))
    try:
        machine.start()
        machine.wait("agent answers on HTTPS", machine.ready, args.limit)
        machine.wait("slot a booted", lambda: machine.boots() == ["a"], 5)
        time.sleep(8)
        machine.type("")
        time.sleep(6)
        machine.shot("1-status")

        def update(folder, name, outcome, slots):
            current["folder"] = folder
            say(f"--- {name} update")
            machine.type("3")
            machine.type("y")
            time.sleep(15)
            machine.shot(f"2-{name}-offer")
            machine.type("UPDATE")
            machine.wait("trial boot", lambda: len(machine.boots()) == len(slots) - outcome, args.limit)
            machine.wait("expected slots " + "".join(slots), lambda: machine.boots() == slots, args.limit)
            machine.wait("agent answers on HTTPS", machine.ready, args.limit)
            time.sleep(25)  # The boot check looks every 3 seconds, then saves the slot.
            machine.type("")
            time.sleep(6)
            machine.shot(f"3-{name}-after")

        slots = ["a"]
        if args.good:
            slots = [*slots, "b"]
            update(args.good, "good", 0, slots)
        if args.broken:
            here = slots[-1]
            slots = [*slots, "a" if here == "b" else "b", here]
            update(args.broken, "broken", 1, slots)
        machine.stop()
    except SystemExit:
        # The log on the serial port is the only view inside, and CI keeps this output.
        print(*(machine.work / "serial.log").read_text(errors="replace").splitlines()[-200:], sep="\n")
        raise
    finally:
        if machine.process and machine.process.poll() is None:
            machine.process.kill()

    records = [json.loads(line) for line in machine.data("/log/netclaw/audit.jsonl").splitlines()]
    (args.work / "audit.jsonl").write_text("".join(json.dumps(item) + "\n" for item in records))
    events = [(item["event"], item["decision"]) for item in records]
    check("setup was applied from the file", ("setup", "applied") in events)
    check("the setup file with the key is gone", machine.config_read("netclaw-setup.json") is None)
    check("skills were admitted", ("skill.admission", "allow") in events)
    check("no skill was refused", ("skill.admission", "deny") not in events)
    check("profile was applied", ("profile.apply", "allow") in events)
    check("the data partition grew", machine.data_size > 3 * 1024 ** 3)
    raw = machine.data("/appliance/secrets.cred") + machine.data("/appliance/settings.json") + machine.data("/netclaw/.openclaw/.env")
    check("the key is not stored in the clear", "sk-ant" not in raw and len(raw) > 200)
    if args.good:
        check("the good update was kept", ("update.trial", "committed") in events)
        probe = machine.data("/netclaw/probe.txt").splitlines()
        if args.probe:
            bad = [line for line in probe if not line.startswith(("refused", "works"))]
            check(f"the agent's sandbox held in {len(probe)} probes {bad or ''}", len(probe) > 20 and not bad)
            check("the agent's own approval was refused", ("agent.request", "deny") in events)
    if args.broken:
        check("the broken update was undone", ("update.trial", "unhealthy") in events and ("update.trial", "rolled-back") in events)
    sys.exit(1 if check.failed else 0)


if __name__ == "__main__":
    main()
