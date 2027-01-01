"""Entry point: netclaw-appliance <command>. Used by systemd units only."""
import sys

from .common import ApplianceError, audit, log


def main(argv=None):
    from . import broker, console, health, models, prepare, recovery, wipe
    commands = {"prepare": prepare.prepare, "console": console.main, "broker": broker.process,
                "boot-check": health.boot_check, "recovery-login": recovery.login,
                "zeroize": lambda: (audit("zeroize", "allow", origin="trigger"), wipe.zeroize())}
    args = sys.argv[1:] if argv is None else argv
    try:
        if len(args) == 2 and args[0] == "fetch-model":
            models.ensure(args[1])
        elif len(args) == 1 and args[0] in commands:
            commands[args[0]]()
        else:
            log("usage: netclaw-appliance " + "|".join([*commands, "fetch-model NAME"]))
            return 2
    except ApplianceError as error:
        log(f"netclaw-appliance {args[0]}: {error}")
        return 1
    return 0
