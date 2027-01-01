import json
import shutil

import pytest

from conftest import REPO

GOOD = {"provider": "anthropic", "api_key": "sk-test-12345678"}


@pytest.fixture
def setup(device):
    shutil.copytree(REPO / "profiles", device.root / "opt/netclaw/profiles")
    shutil.copy(REPO / "config/models.json", device.root / "opt/netclaw/models.json")
    return device.module("setup")


def test_defaults(setup):
    settings, private = setup.validate(GOOD)
    assert settings["profile"] == "minimal" and settings["hostname"] == "netclaw"
    assert private["env"] == {"ANTHROPIC_API_KEY": "sk-test-12345678"}
    assert "sk-test" not in json.dumps(settings)


@pytest.mark.parametrize("change", [
    {"provider": "nope"}, {"api_key": ""}, {"api_key": "has space in it"}, {"hostname": "-bad"}, {"hostname": "localhost"}, {"hostname": "a\nb"},
    {"timezone": "../../etc/shadow"}, {"profile": "../x"}, {"profile": "absent"}, {"surprise": 1},
    {"env": {"LD_PRELOAD": "/x"}}, {"env": {"NODE_OPTIONS": "--require=/x"}}, {"env": {"A": "x\ny"}}, {"env": {"OPENCLAW_HOME": "x"}},
    {"address": "10.0.0.300/24"}, {"dns": ["x"]}, {"wifi": {"ssid": "x", "psk": "short", "country": "US"}},
    {"update_url": "file:///etc"}, {"local_model": "unknown"}, {"provider": "custom"}, {"provider": "custom", "base_url": "http://x/v1"}])
def test_rejected(setup, change):
    with pytest.raises(Exception) as error:
        setup.validate({**GOOD, **change})
    assert type(error.value).__name__ == "ApplianceError"


def test_rejected_setup_file_stays_and_reports_without_the_key(setup, tmp_path):
    (tmp_path / "netclaw-setup.json").write_text(json.dumps({**GOOD, "hostname": "BAD HOST"}))
    assert setup.import_file(tmp_path) is False
    assert (tmp_path / "netclaw-setup.json").exists()
    result = (tmp_path / "netclaw-setup-result.txt").read_text()
    assert "hostname" in result and "sk-test" not in result


def test_accepted_setup_file_is_removed(setup, tmp_path, monkeypatch):
    saved = {}
    monkeypatch.setattr(setup.secrets, "save", saved.update)
    monkeypatch.setattr(setup.secrets, "load", dict)
    (tmp_path / "netclaw-setup.json").write_text(json.dumps(GOOD))
    assert setup.import_file(tmp_path) is True
    assert not (tmp_path / "netclaw-setup.json").exists()
    assert len(saved["gateway_token"]) >= 32


@pytest.mark.parametrize("name", [path.stem for path in (REPO / "profiles").glob("*.json")])
def test_shipped_profiles_build_a_config(setup, device, name):
    prepare = device.module("prepare")
    profile = prepare.load_profile(name)
    settings, _ = setup.validate({**GOOD, "profile": name, "local_model": "qwen3-4b"})
    seed = {"mcp": {"servers": {server: {"command": "x"} for server in profile["mcp_servers"]}}}
    models = json.loads((REPO / "config/models.json").read_text())
    config = prepare.openclaw_config(settings, profile, {"exec"}, seed, {}, models)
    assert not any("localhost" in item or "127." in item for item in config["gateway"]["controlUi"]["allowedOrigins"])
    assert set(config["mcp"]["servers"]) == set(profile["mcp_servers"])
    assert "group:runtime" not in config["tools"]["deny"]
    assert "sk-test" not in json.dumps(config)
    assert "group:runtime" in prepare.openclaw_config(settings, profile, set(), seed, {}, models)["tools"]["deny"]


def test_profile_cannot_override_protected_sections(setup, device):
    prepare = device.module("prepare")
    path = device.root / "opt/netclaw/profiles/minimal.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "openclaw": {"gateway": {}}}))
    with pytest.raises(Exception, match="protected"):
        prepare.load_profile("minimal")
