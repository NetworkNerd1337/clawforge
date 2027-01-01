import json
import os
import time

import pytest

ALL = {"skills": ["demo"], "capabilities": ["exec", "net.outbound", "appliance.request"]}


def log(device):
    return [json.loads(line) for line in (device.root / "var/log/netclaw/audit.jsonl").read_text().splitlines()]


def denied(device, text):
    assert device.module("skills").admit(ALL) == {}
    assert not list((device.root / "run/netclaw/skills").iterdir())
    record = log(device)[-1]
    assert record["decision"] == "deny" and text in record["reason"], record


def test_signed_skill_is_admitted(device, make_skill):
    make_skill()
    assert list(device.module("skills").admit(ALL)) == ["demo"]
    assert (device.root / "run/netclaw/skills/demo/SKILL.md").exists()
    assert log(device)[-1]["decision"] == "allow"


def test_unsigned(device, make_skill):
    make_skill(sign=False)
    denied(device, "unsigned")


def test_changed_content(device, make_skill):
    (make_skill() / "helper.py").write_text("print('evil')\n")
    denied(device, "content does not match")


def test_added_file(device, make_skill):
    (make_skill() / "extra.py").write_text("x")
    denied(device, "content does not match")


def test_new_executable_bit(device, make_skill):
    (make_skill() / "helper.py").chmod(0o755)
    denied(device, "content does not match")


def test_symlink(device, make_skill):
    os.symlink("/etc/shadow", make_skill() / "link")
    denied(device, "unsupported file type")


def test_untrusted_key(device, make_skill):
    make_skill(key="other")
    denied(device, "does not match a trusted key")


def test_update_key_cannot_sign_skills(device, make_skill):
    make_skill(key="update")
    denied(device, "does not match a trusted key")


def test_expired(device, make_skill):
    make_skill(days=0)
    denied(device, "expired")


def test_clock_set_back_does_not_revive_an_expired_skill(device, make_skill, monkeypatch):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1600000000")
    make_skill(days=30)
    monkeypatch.setattr(time, "time", lambda: 1600000100.0)
    denied(device, "expired")


def test_capability_outside_profile(device, make_skill):
    make_skill(capabilities=["net.raw"])
    denied(device, "capability not allowed by profile: net.raw")


def test_renamed_skill(device, make_skill):
    source = make_skill("other-name")
    source.rename(source.with_name("demo"))
    denied(device, "different skill")


def test_edited_manifest(device, make_skill):
    path = make_skill() / ".netclaw-skill.json"
    path.write_text(path.read_text().replace('"capabilities":["exec"', '"capabilities":["net.raw","exec"'))
    denied(device, "does not match a trusted key")


def test_unknown_capability_is_refused_when_signing(device, make_skill):
    with pytest.raises(device.module("common").ApplianceError):
        make_skill(capabilities=["root"])


def test_newer_catalog_copy_wins_and_bad_copy_falls_back(device, make_skill, monkeypatch):
    now = int(time.time())
    monkeypatch.setenv("SOURCE_DATE_EPOCH", str(now - 1000))
    make_skill(body="old")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", str(now))
    newer = make_skill(where=device.root / "data/catalog/skills", body="new")
    skills = device.module("skills")
    skills.admit(ALL)
    admitted = device.root / "run/netclaw/skills/demo/SKILL.md"
    assert "new" in admitted.read_text()
    (newer / "SKILL.md").write_text("---\nname: demo\n---\nevil\n")
    skills.admit(ALL)
    assert "old" in admitted.read_text()


def test_audit_chain(device):
    common = device.module("common")
    for number in range(5):
        common.audit("test", "allow", number=number)
    assert common.verify_audit() == 5
    path = device.root / "var/log/netclaw/audit.jsonl"
    original = path.read_text()
    path.write_text(original.replace('"number":2', '"number":9'))
    with pytest.raises(common.ApplianceError, match="record 3"):
        common.verify_audit()
    lines = original.splitlines(keepends=True)
    path.write_text("".join(lines[:1] + lines[2:]))
    with pytest.raises(common.ApplianceError, match="record 2"):
        common.verify_audit()


def test_audit_survives_a_half_written_record(device):
    common = device.module("common")
    common.audit("test", "allow")
    path = device.root / "var/log/netclaw/audit.jsonl"
    with open(path, "a") as stream:
        stream.write('{"seq": 1, "ha')
    record = common.audit("test", "allow")
    assert (path.parent / record["previous_log"]).read_text().endswith('"ha')
    assert common.verify_audit() == 1
