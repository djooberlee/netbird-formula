"""netbird_user_sync_authentik.py against fakes of both APIs."""
import json

import pytest

import fake_authentik
import fake_netbird

import netbird_user_sync_authentik as sync


@pytest.fixture
def authentik():
    with fake_authentik.FakeAuthentik() as server:
        server.add("ok@example.org", "DevOps")
        server.add("other@example.org", "QA")
        server.add("admin@example.org", "authentik Admins", "QA")
        yield server


@pytest.fixture
def env(fake, authentik):
    return {"NETBIRD_URL": fake.url, "NETBIRD_TOKEN": fake_netbird.TOKEN,
            "AUTHENTIK_URL": authentik.url + "/", "AUTHENTIK_TOKEN": fake_authentik.TOKEN,
            "ALLOWED_GROUPS": json.dumps(["authentik Admins", "DevOps"]), "MAX_BLOCK": "3"}


@pytest.fixture
def run(env, capsys):
    def call(*argv):
        capsys.readouterr()
        code = sync.main(list(argv), env)
        out, err = capsys.readouterr()
        assert fake_netbird.TOKEN not in out + err and fake_authentik.TOKEN not in out + err
        return code, out, err
    return call


def blocked(fake):
    return sorted(u["id"] for u in fake.users if u["is_blocked"])


def test_req_u_1_who_is_blocked(run, fake, authentik):
    authentik.add("off@example.org", "DevOps", active=False)
    fake.add_user("ok", "ok@example.org")
    fake.add_user("off", "off@example.org")
    fake.add_user("group", "other@example.org")
    fake.add_user("gone", "gone@example.org")
    code, out, _ = run("--apply")
    assert code == 0 and blocked(fake) == ["gone", "group", "off"]
    for line in ("blocked: off@example.org (deactivated in Authentik)",
                 "blocked: other@example.org (not in any allowed group)",
                 "blocked: gone@example.org (not found in Authentik)"):
        assert line in out


def test_req_u_1_email_case_and_spaces(run, fake, authentik):
    authentik.add(" Mixed@Example.org", "DevOps")
    fake.add_user("mixed", "mixed@example.ORG ")
    assert run("--apply")[0] == 0 and blocked(fake) == []


def test_req_u_1_request_keeps_role_and_groups(run, fake):
    fake.add_user("a|b/c", "gone@example.org", role="admin", auto_groups=["g1", "g2"])
    assert run("--apply")[0] == 0
    assert fake.writes() == [("PUT", "/api/users/a%7Cb%2Fc", {
        "role": "admin", "auto_groups": ["g1", "g2"], "is_blocked": True})]


def test_req_u_2_skipped_users(run, fake):
    fake.add_user("owner", "gone@example.org", role="owner")
    fake.add_user("local", "gone@example.org", idp_id="local")
    fake.add_user("service", "gone@example.org", is_service_user=True)
    fake.add_user("blocked", "gone@example.org", is_blocked=True)
    fake.add_user("nomail", "")
    code, out, _ = run("--apply")
    assert code == 0 and fake.writes() == []
    assert out == "skipped, no email: nomail\n"


def test_req_u_3_never_unblocks(run, fake):
    fake.add_user("back", "ok@example.org", is_blocked=True)
    assert run("--apply")[0] == 0 and blocked(fake) == ["back"] and fake.writes() == []


def nothing_done(result, fake):
    assert result[0] == 1 and result[2].startswith("ERROR") and fake.writes() == []
    assert result[2].count("\n") == 1


@pytest.mark.parametrize("answer", [
    (503, "{}"), (403, "{}"), (200, "<html>"), (200, "[]"), (200, "null"), (200, "{}"),
    (200, '{"results":[],"pagination":{"next":0}}'), (200, '{"results":[]}'),
    (200, '{"results":{},"pagination":{"next":0}}'), (200, '{"results":[1],"pagination":{"next":0}}'),
    (200, '{"results":[{"email":"a","is_active":true}],"pagination":{"next":0}}'),
    (200, '{"results":[{"email":"a","is_active":true,"groups_obj":null}],"pagination":{"next":0}}'),
    (200, '{"results":[{"email":"a","groups_obj":[]}],"pagination":{"next":0}}'),
    (200, '{"results":[{"email":"a","is_active":true,"groups_obj":[]}],"pagination":{"next":1}}')])
def test_req_u_4_strange_authentik(run, fake, authentik, answer):
    fake.add_user("ok", "ok@example.org")
    authentik.answer = answer
    nothing_done(run("--apply"), fake)
    assert len(authentik.requests) < 5


def test_req_u_4_second_page_fails(run, fake, authentik):
    fake.add_user("admin", "admin@example.org")
    authentik.broken_page = 2
    nothing_done(run("--apply"), fake)


def test_req_u_4_no_active_users(run, fake, authentik):
    for user in authentik.users:
        user["is_active"] = False
    fake.add_user("ok", "ok@example.org")
    result = run("--apply")
    nothing_done(result, fake)
    assert "no active users" in result[2]


def test_req_u_4_active_flag_must_be_a_boolean(run, fake, authentik):
    """The text "false" would count as active."""
    authentik.add("text@example.org", "DevOps")["is_active"] = "false"
    nothing_done(run("--apply"), fake)


def test_req_u_4_nobody_in_an_allowed_group(run, fake, env):
    """A renamed group must not lock a small team out."""
    fake.add_user("ok", "ok@example.org")
    env["ALLOWED_GROUPS"] = '["Devops"]'
    result = run("--apply")
    nothing_done(result, fake)
    assert "Devops" in result[2]


def test_req_u_4_authentik_is_away(run, fake, env, monkeypatch):
    monkeypatch.setattr(sync, "TIMEOUT", 0.2)
    env["AUTHENTIK_URL"] = "http://127.0.0.1:1"
    fake.add_user("ok", "ok@example.org")
    nothing_done(run("--apply"), fake)


@pytest.mark.parametrize("body", ["{}", "null", "[1]", "oops", '[{"id":"x"}]'])
def test_req_u_4_strange_netbird(run, fake, body):
    fake.fail("GET", "/api/users", status=200, body=body)
    nothing_done(run("--apply"), fake)


def test_req_u_5_limit(run, fake, env):
    for i in range(4):
        fake.add_user("u%d" % i, "gone%d@example.org" % i)
    result = run("--apply")
    nothing_done(result, fake)
    assert "4 users" in result[2] and "gone3@example.org" in result[2]
    env["MAX_BLOCK"] = "4"
    assert run("--apply")[0] == 0 and len(blocked(fake)) == 4


def test_req_u_6_dry_run(run, fake):
    fake.add_user("gone", "gone@example.org")
    code, out, _ = run()
    assert code == 0 and fake.writes() == [] and "would block: gone@example.org" in out


def test_req_u_6_wrong_argument_is_an_error(run, fake):
    with pytest.raises(SystemExit) as stop:
        run("--aply")
    assert stop.value.code == 2 and fake.requests == []


def test_req_u_7_two_accounts_with_one_email(run, fake, authentik):
    authentik.add("two@example.org", "DevOps", active=False)
    authentik.add("Two@example.org", "DevOps")
    authentik.add("split@example.org", "DevOps", active=False)  # in the group but not active
    authentik.add("split@example.org", "QA")                    # active but not in the group
    fake.add_user("two", "two@example.org")
    fake.add_user("split", "split@example.org")
    assert run("--apply")[0] == 0 and blocked(fake) == ["split"]


def test_second_run_does_nothing(run, fake):
    fake.add_user("gone", "gone@example.org")
    run("--apply")
    fake.requests.clear()
    assert run("--apply") == (0, "", "") and fake.writes() == []


def test_req_u_8_echoed_tokens_are_hidden(run, fake, authentik):
    fake.add_user("gone", "gone@example.org")
    fake.fail("PUT", ".", body='{"message":"Token %s"}' % fake_netbird.TOKEN)
    assert run("--apply")[0] == 1


def test_req_u_8_redirect_is_not_followed(run, fake, authentik):
    fake.fail("GET", "/api/users", status=302, body="", headers={"Location": authentik.url + "/x"})
    before = len(authentik.requests)
    nothing_done(run("--apply"), fake)
    assert not any(p == "/x" for p in authentik.requests[before:])


def test_req_u_11_one_failure_does_not_protect_the_others(run, fake):
    for name in ("a", "b", "c"):
        fake.add_user(name, "gone-%s@example.org" % name)
    fake.fail("PUT", "/users/a")
    code, out, err = run("--apply")
    assert code == 1 and blocked(fake) == ["b", "c"]
    assert "gone-a@example.org" in err and "boom" in err and "gone-a" not in out


@pytest.mark.parametrize("key", ["NETBIRD_URL", "NETBIRD_TOKEN", "AUTHENTIK_URL",
                                 "AUTHENTIK_TOKEN", "ALLOWED_GROUPS", "MAX_BLOCK"])
@pytest.mark.parametrize("value", [None, "", " "])
def test_req_u_13_missing_setting(run, fake, authentik, env, key, value):
    if value is None:
        del env[key]
    else:
        env[key] = value
    result = run("--apply")
    nothing_done(result, fake)
    assert key in result[2] and not fake.requests and not authentik.requests


@pytest.mark.parametrize("key,value", [
    ("ALLOWED_GROUPS", "[]"), ("ALLOWED_GROUPS", '"DevOps"'), ("ALLOWED_GROUPS", "DevOps"),
    ("ALLOWED_GROUPS", "[1]"), ("ALLOWED_GROUPS", '[""]'), ("MAX_BLOCK", "x"), ("MAX_BLOCK", "-1")])
def test_req_u_13_bad_setting(run, fake, env, key, value):
    env[key] = value
    result = run("--apply")
    nothing_done(result, fake)
    assert key in result[2] and not fake.requests
