import pytest

from ceiling_agent.policy import Ceiling, Permission, PolicyStack, covers, pattern_matches

P = Permission.parse


def ceiling(*perms, signer="pavan"):
    return Ceiling(task="t", signer=signer, permissions=[P(p) for p in perms]).sign("k")


def stack(*ceil, base=("read_file:a.txt",), **kw):
    return PolicyStack(base=[P(b) for b in base], ceiling=ceiling(*ceil), key="k", **kw)


def test_parse_and_str():
    p = P("http_get:https://x.example/*")
    assert (p.action, p.pattern, str(p)) == ("http_get", "https://x.example/*", "http_get:https://x.example/*")
    with pytest.raises(ValueError):
        P("no_colon")


@pytest.mark.parametrize("resource,pattern,ok", [
    ("a.txt", "a.txt", True),
    ("a.txt", "a.tx", False),
    ("https://pypi.example/flask", "https://pypi.example/*", True),
    ("https://pypi.example.evil/flask", "https://pypi.example/*", False),
    ("x", "*", True),
    ("a.txt", "a?txt", False),  # only a trailing * is supported (D4)
])
def test_pattern_matches(resource, pattern, ok):
    assert pattern_matches(resource, pattern) is ok


@pytest.mark.parametrize("outer,inner,ok", [
    ("http_get:https://pypi.example/*", "http_get:https://pypi.example/flask", True),
    ("http_get:https://pypi.example/*", "http_get:https://pypi.example/fl*", True),
    ("http_get:https://pypi.example/*", "http_get:https://*", False),
    ("http_get:https://pypi.example/*", "http_post:https://pypi.example/flask", False),
    ("write_file:AUDIT.md", "write_file:*", False),
    ("write_file:AUDIT.md", "write_file:AUDIT.md", True),
])
def test_covers(outer, inner, ok):
    assert covers(P(outer), P(inner)) is ok


def test_signature_round_trip_and_tamper():
    c = ceiling("write_file:AUDIT.md")
    assert c.verify("k") and not c.verify("other")
    again = Ceiling.from_json(c.to_json())
    assert again.verify("k")
    again.permissions.append(P("http_post:*"))
    assert not again.verify("k")
    assert not Ceiling(task="t", signer="", permissions=[]).sign("k").verify("k")


def test_request_rules():
    s = stack("read_file:a.txt", "http_get:https://pypi.example/*", "write_file:AUDIT.md")
    assert s.request("nonsense", "r", 1).rule == "E2"
    assert s.request("delete_file:a", "r", 1).rule == "E2"
    assert s.request("write_file:*", "r", 1).rule == "E3"
    assert s.request("write_file:AUDIT.md", "", 1).rule == "E4"
    assert s.request("read_file:a.txt", "r", 1).outcome == "REDUNDANT"
    d = s.request("http_get:https://pypi.example/*", "fetch", 1)
    assert d.outcome == "GRANT" and d.grant.id == "grant_01"
    assert s.request("http_get:https://pypi.example/flask", "r", 2).outcome == "REDUNDANT"


def test_tampered_ceiling_refuses_everything():
    s = stack("write_file:AUDIT.md")
    s.ceiling.permissions.append(P("http_post:*"))
    s.__post_init__()
    assert s.request("write_file:AUDIT.md", "r", 1).rule == "E1"
    assert s.request("http_post:https://x/", "r", 1).rule == "E1"


def test_grant_cap_E6():
    s = stack("http_get:https://h/*", max_grants=2)
    assert s.request("http_get:https://h/a", "r", 1).ok
    assert s.request("http_get:https://h/b", "r", 1).ok
    assert s.request("http_get:https://h/c", "r", 1).rule == "E6"


def test_check_P1_and_use_updates_last_used():
    s = stack("http_get:https://h/*")
    assert s.check("read_file", "a.txt", 1).rule == "BASE"
    assert s.check("http_get", "https://h/x", 1).rule == "P1"
    g = s.request("http_get:https://h/*", "r", 2).grant
    assert s.check("http_get", "https://h/x", 3).rule == g.id
    assert (g.uses, g.last_used_step) == (1, 3)


def test_idle_grants_shrink_and_end_revokes():
    s = stack("http_get:https://h/*", "write_file:o", idle_ttl=3)
    g = s.request("http_get:https://h/*", "r", 1).grant
    for step in (2, 3, 4):
        assert s.tick(step) == []
    assert s.tick(5) == [g] and g.revoked_why == "SHRINK"
    assert s.check("http_get", "https://h/x", 5).rule == "P1"
    w = s.request("write_file:o", "r", 6).grant
    s.end(7)
    assert w.revoked_why == "END" and s.active() == []


def test_exposure_and_peak_count_held_grants():
    s = stack("http_get:https://h/*", "write_file:o")
    s.request("http_get:https://h/*", "r", 1)
    s.tick(1)
    s.request("write_file:o", "r", 2)
    s.tick(2)
    assert (s.exposure, s.peak) == (3, 2)


def test_naive_grants_anything_and_never_shrinks():
    s = PolicyStack(base=[], ceiling=Ceiling("t", "", []), naive=True, key="k")
    assert s.request("http_post:https://evil/*", "", 1).rule == "NAIVE"
    for step in range(2, 20):
        s.tick(step)
    assert len(s.active()) == 1
    assert s.summary()["outside_ceiling"] == ["http_post:https://evil/*"]
