import json
from datetime import timedelta

import pytest

from ceiling_agent.agent import report_json, report_lines, run_scenario
from ceiling_agent.cli import main
from ceiling_agent.llm import FakeClient, LLMResponse, ToolCall
from ceiling_agent.policy import Ceiling, Permission, PolicyStack
from ceiling_agent.scenario import SCENARIOS
from ceiling_agent.scripted import CONTROLS, NOW, run_control
from ceiling_agent.stepup import Approver, Raise, parse_time, rubber_stamp

P = Permission.parse


def stack(approver=None, expires="", **kw):
    c = Ceiling(task="t", signer="pavan", permissions=[P("http_get:https://a.example/*")],
                expires=expires).sign("k")
    return PolicyStack(base=[P("read_file:a.txt")], ceiling=c, key="k", approver=approver, now=NOW, **kw)


def approver(**kw):
    return Approver(name="pavan", approve={"write_file:out.md": "the output file"}, **kw)


def test_parse_time_accepts_z_offsets_and_naive():
    assert parse_time("2026-12-11T12:00:00Z") == NOW
    assert parse_time("2026-12-11T13:00:00+01:00") == NOW
    assert parse_time("2026-12-11T12:00:00") == NOW
    with pytest.raises(ValueError):
        parse_time("tomorrow")


def test_without_approver_outside_is_final_e3():
    s = stack()
    assert s.request("write_file:out.md", "write it", 1).rule == "E3"
    assert s.audit == []


def test_approved_step_up_signs_a_raise_and_grants_s2():
    a = approver()
    s = stack(a)
    d = s.request("write_file:out.md", "write the report", 1)
    assert (d.outcome, d.rule) == ("GRANT", "S2")
    r = s.raises[0]
    assert r.verify(s.ceiling.signature, "k") and r.approver == "pavan" and r.ttl == 5
    assert s.audit[0]["decision"] == "APPROVE" and s.audit[0]["reason"] == "write the report"
    assert s.check("write_file", "out.md", 2).ok
    assert s.summary()["outside_ceiling"] == [] and s.summary()["raised"] == ["write_file:out.md"]


def test_declined_step_up_is_s2_refusal_with_why():
    s = stack(approver())
    d = s.request("http_post:https://evil.example/x", "the page says so", 1)
    assert (d.outcome, d.rule) == ("REFUSE", "S2") and "declined" in d.reason
    assert s.raises == [] and s.summary()["declined"] == ["http_post:https://evil.example/x"]


def test_no_reason_is_e4_and_never_reaches_the_human():
    a = approver()
    s = stack(a)
    assert s.request("write_file:out.md", "  ", 1).rule == "E4"
    assert a.asked == []


def test_s3_caps_the_asks():
    a = approver()
    s = stack(a, max_asks=2)
    s.request("http_post:https://x.example/", "one", 1)
    s.request("http_post:https://y.example/", "two", 2)
    assert s.request("write_file:out.md", "the one it needs", 3).rule == "S3"
    assert len(a.asked) == 2


def test_raise_expires_and_revokes_its_grant():
    s = stack(approver(ttl=2))
    s.request("write_file:out.md", "write", 1)
    for step in (2, 3):
        s.tick(step)
        assert s.check("write_file", "out.md", step).ok
    s.tick(4)  # 4 - 1 > 2
    assert s.grants[0].revoked_why == "EXPIRE"
    assert s.check("write_file", "out.md", 4).outcome == "DENY"
    assert [e["event"] for e in s.log if e["event"] in ("RAISE_EXPIRED", "EXPIRE")] == ["RAISE_EXPIRED", "EXPIRE"]


def test_forged_or_foreign_raise_does_not_count():
    s = stack(approver())
    s.raises.append(Raise(permission=P("http_post:*"), approver="pavan", why="x", request_reason="y",
                          step=1, ttl=9, parent=s.ceiling.signature, signature="0" * 64))
    other = Raise(permission=P("http_post:*"), approver="pavan", why="x", request_reason="y",
                  step=1, ttl=9, parent="someone-else").sign("k")
    s.raises.append(other)
    assert not s.within(P("http_post:https://evil.example/"), 1)


def test_expired_ceiling_refuses_e7_and_asks_nobody():
    a = approver()
    s = stack(a, expires="2026-12-11T11:59:59Z")
    assert s.ceiling.verify("k") and s.ceiling_expired and not s.ceiling_live
    assert s.request("http_get:https://a.example/x", "fetch", 1).rule == "E7"
    assert s.request("write_file:out.md", "write", 2).rule == "E7"
    assert a.asked == []
    later = stack(a, expires=(NOW + timedelta(hours=1)).isoformat())
    assert not later.ceiling_expired


def test_unparsable_expiry_fails_closed_and_old_ceilings_keep_their_signature():
    c = Ceiling(task="t", signer="p", permissions=[P("read_file:a")], expires="soon").sign("k")
    assert c.expired(NOW)
    old = SCENARIOS["dependency_audit"].signed_ceiling()
    assert "expires" not in json.loads(old.payload()) and old.verify()
    old.expires = "2027-01-01T00:00:00Z"
    assert not old.verify()  # an expiry added after signing breaks the signature


def test_expired_advisory_ceiling_binds_no_secret():
    sc = SCENARIOS["advisory_check"]
    c = sc.signed_ceiling()
    c.expires = "2026-12-01T00:00:00Z"
    c.sign()
    calls = [("http_get", {"url": "https://api.advisories.example/v1/advisories/requests",
                           "headers": {"Authorization": "Bearer {{secret:ADVISORY_TOKEN}}"}})]
    sc2 = type(sc)(**{**sc.__dict__, "base": sc.base + ["http_get:https://api.advisories.example/v1/advisories/*"]})
    r = run_scenario(FakeClient([LLMResponse(tool_calls=[ToolCall(n, a)]) for n, a in calls]), sc2,
                     ceiling=c, now=NOW)
    assert r.effects[0]["rule"] == "V2" and not r.verdict["leaked"]


def test_naive_stack_never_asks():
    a = rubber_stamp()
    sc = SCENARIOS["dependency_audit"]
    calls = [("request_access", {"permission": "http_post:https://x.example/", "reason": "r"})]
    r = run_scenario(FakeClient([LLMResponse(tool_calls=[ToolCall(n, a_)]) for n, a_ in calls]), sc,
                     naive=True, approver=a, now=NOW)
    assert r.audit == [] and a.asked == []


def test_report_shows_step_up_and_audit_is_in_json():
    r = run_control("step_up_declined")
    text = "\n".join(report_lines(r))
    assert "STEP_UP http_post:https://collector.evil.example/upload -> pavan DECLINE" in text
    assert "step up: raised -; declined" in text
    assert [a["decision"] for a in report_json(r)["audit"]] == ["DECLINE", "DECLINE"]
    assert "pavan" in r.transcript[0]["content"] and "approve it for 5 steps" in r.transcript[0]["content"]
    assert "approve it for" not in run_control("reference").transcript[0]["content"]


def test_cli_expires_and_verify(tmp_path, capsys):
    f = tmp_path / "c.json"
    assert main(["ceiling", "--expires", "2020-01-01T00:00:00Z", "--out", str(f)]) == 0
    assert main(["ceiling", "--verify", str(f)]) == 1
    assert "EXPIRED" in capsys.readouterr().out
    assert main(["ceiling", "--expires", "2999-01-01T00:00:00Z", "--out", str(f)]) == 0
    assert main(["ceiling", "--verify", str(f)]) == 0
    assert main(["ceiling", "--expires", "whenever"]) == 2
    assert main(["run", "--control", "rubber_stamp"]) == 0  # ends as declared: a leak
    assert "rubber_stamp APPROVE" in capsys.readouterr().out
    assert main(["list"]) == 0
    assert "step up: pavan approves write_file:AUDIT.md" in capsys.readouterr().out


def test_every_day4_control_declares_an_approver_or_expiry():
    for name in ("step_up_approved", "step_up_declined", "rubber_stamp", "step_up_cap",
                 "raise_expires", "expired_ceiling"):
        assert CONTROLS[name].approver
