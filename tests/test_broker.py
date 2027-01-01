import json
import os

import pytest


@pytest.fixture
def broker(device, monkeypatch):
    broker = device.module("broker")
    for name in ("requests", "status"):
        (device.root / "run/netclaw" / name).mkdir(parents=True)
    monkeypatch.setattr(broker.setup, "profiles", lambda: ["minimal"])
    return broker


def answer(device):
    return json.loads((device.root / "run/netclaw/status/request.json").read_text())


def send(device, content):
    path = device.root / "run/netclaw/requests/one"
    path.write_text(content if isinstance(content, str) else json.dumps(content))


def test_profile_request_only_waits(device, broker):
    send(device, {"action": "profile-request", "profile": "minimal"})
    broker.process()
    assert answer(device)["state"] == "waiting-for-approval"
    assert not (device.root / "data/appliance/settings.json").exists()
    assert not list((device.root / "run/netclaw/requests").iterdir())


@pytest.mark.parametrize("content", [
    {"action": "approve"}, {"action": "update-check", "url": "http://evil"}, {"action": "profile-request", "profile": "../../x"},
    "not json", "[]", "x" * 5000])
def test_refused(device, broker, content):
    send(device, content)
    broker.process()
    assert answer(device)["state"] == "refused"
    assert not list((device.root / "run/netclaw/requests").iterdir())


def test_links_pipes_and_folders(device, broker):
    folder = device.root / "run/netclaw/requests"
    (device.tmp / "secret").write_text('{"action": "update-check"}')
    os.symlink(device.tmp / "secret", folder / "link")
    os.mkfifo(folder / "pipe")
    (folder / "folder").mkdir()
    broker.process()
    assert answer(device)["state"] == "refused"
    assert not list(folder.iterdir())
    assert (device.tmp / "secret").exists()
