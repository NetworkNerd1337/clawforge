"""systemd drops a random unit when units wait for each other in a circle."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

UNITS = Path(__file__).resolve().parents[1] / "rootfs/etc/systemd/system"


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="needs systemd")
def test_units_have_no_ordering_cycle(tmp_path):
    for path in [*UNITS.glob("*.service"), *UNITS.glob("*.path")]:
        shutil.copy(path, tmp_path)
    result = subprocess.run(["systemd-analyze", "verify", *map(str, sorted(tmp_path.iterdir()))], capture_output=True, text=True,
                            env={**os.environ, "SYSTEMD_UNIT_PATH": f"{tmp_path}:"})
    # Programs that are only in the image are reported too, and do not matter here.
    assert "cycl" not in result.stderr.lower(), result.stderr
