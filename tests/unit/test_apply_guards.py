"""Safety limits, failures and the contract with Salt."""
import io
import json
import os
import time

import pytest

from fake_netbird import TOKEN

import netbird_apply as na


def fill(desired, count, net="net", start=0):
    desired["networks"].setdefault(net, {}).setdefault("resources", []).extend(
        {"name": "%s-%d" % (net, i), "groups": ["servers"],
         "address": "10.%d.%d.%d" % (start, i // 250, i % 250 + 1)} for i in range(count))
    return desired


def refused(result, fake):
    assert result.code == 1
    assert result.changed is False
    assert fake.writes() == []


# --- mass delete ---

def test_req_p_22_absolute_limit(run, fake, desired):
    run("apply", fill(desired, 200))
    fake.requests.clear()
    resources = desired["networks"]["net"]["resources"]
    del resources[-26:]
    result = run("apply", desired)
    refused(result, fake)
    assert "26" in result.comment and "net-174" in result.comment
    refused(run("plan", desired), fake)
    desired["limits"] = {"allow_mass_delete": True}
    assert run("apply", desired).counts == (0, 0, 26)


def test_req_p_22_at_the_limit_is_allowed(run, fake, desired):
    run("apply", fill(desired, 200))
    del desired["networks"]["net"]["resources"][-25:]
    assert run("apply", desired).counts == (0, 0, 25)


def test_req_p_22_percent(run, fake, desired):
    run("apply", fill(desired, 8))  # 11 resources
    fake.requests.clear()
    resources = desired["networks"]["net"]["resources"]
    del resources[-3:]
    result = run("apply", desired)
    refused(result, fake)
    assert "%" in result.comment
    desired["limits"] = {"max_delete_percent": 30}
    assert run("apply", desired).counts == (0, 0, 3)


def test_req_p_22_two_of_eleven_is_allowed(run, fake, desired):
    run("apply", fill(desired, 8))
    del desired["networks"]["net"]["resources"][-2:]
    assert run("apply", desired).counts == (0, 0, 2)


def test_req_p_22_exactly_at_the_percentage_is_allowed(run, fake, desired):
    run("apply", fill(desired, 12))  # 15 resources, 20 % is 3
    del desired["networks"]["net"]["resources"][-3:]
    assert run("apply", desired).counts == (0, 0, 3)


def test_req_p_22_percent_is_ignored_for_ten_objects(run, fake, desired):
    run("apply", fill(desired, 7))  # 10 resources
    del desired["networks"]["net"]["resources"][-3:]
    assert run("apply", desired).counts == (0, 0, 3)


def test_req_p_22_percent_min_objects_from_pillar(run, fake, desired):
    run("apply", fill(desired, 7))  # 10 resources
    fake.requests.clear()
    del desired["networks"]["net"]["resources"][-3:]
    desired["limits"] = {"percent_min_objects": 9}
    result = run("apply", desired)
    refused(result, fake)
    assert "%" in result.comment


def test_req_p_22_one_policy_of_three(run, fake, desired):
    for name in ("second", "third"):
        desired["policies"][name] = desired["policies"]["access"]
    run("apply", desired)
    del desired["policies"]["third"]
    assert run("apply", desired).counts == (0, 0, 1)


def test_req_p_22_absolute_limit_for_few_objects(run, fake, desired):
    run("apply", fill(desired, 7))
    fake.requests.clear()
    del desired["networks"]["net"]["resources"][-3:]
    desired["limits"] = {"max_delete": 2}
    refused(run("apply", desired), fake)


def test_req_p_22_types_are_counted_separately(run, fake, desired):
    """Many resources do not switch the percentage on for few policies, and the other way."""
    desired["policies"]["second"] = desired["policies"]["access"]
    run("apply", fill(desired, 20))
    fake.requests.clear()
    del desired["policies"]["second"]
    assert run("plan", desired).code == 0
    del desired["networks"]["net"]["resources"][-5:]
    result = run("apply", desired)
    refused(result, fake)
    assert "type resource" in result.comment and "type policy" not in result.comment


def test_req_p_22_network_counts_with_its_content(run, fake, desired):
    for i in range(10):
        desired["networks"]["n%d" % i] = {}
    run("apply", fill(desired, 30, "n9"))
    fake.requests.clear()
    del desired["networks"]["n9"]
    desired["limits"] = {"max_delete_percent": 100}
    result = run("apply", desired)
    refused(result, fake)
    assert "31" in result.comment


def test_req_p_22_absent_network_counts_with_its_content(run, fake, desired):
    nid = fake.add_network("pilot")
    for i in range(30):
        fake.add_resource(nid, "p%d" % i, "10.9.0.%d" % (i + 1))
    desired["absent"] = {"networks": ["pilot"]}
    refused(run("apply", desired), fake)
    desired["limits"] = {"allow_mass_delete": True}
    assert run("apply", desired).counts == (9, 0, 31)


def test_req_p_23_zero_networks(run, applied, desired):
    desired["networks"] = {}
    desired["limits"] = {"max_delete": 1000, "max_delete_percent": 100}
    result = run("apply", desired)
    refused(result, applied)
    assert "no networks" in result.comment
    desired["limits"]["allow_mass_delete"] = True
    assert run("apply", desired).code == 0
    assert applied.networks == {}


def test_req_p_23_empty_panel_is_fine(run, fake, desired):
    desired["networks"] = {}
    assert run("apply", desired).code == 0


# --- the panel fails ---

READS = ["/api/groups", "/api/peers", "/api/networks$", "/resources$", "/routers$",
         "/api/policies", "/api/accounts"]


@pytest.mark.parametrize("path", READS)
def test_req_p_21_failed_read_changes_nothing(run, applied, desired, path):
    desired["groups"]["new"] = {}
    applied.fail("GET", path)
    refused(run("apply", desired), applied)


@pytest.mark.parametrize("answer", [
    {"status": 500}, {"status": 401}, {"status": 403}, {"status": 429}, {"status": 204, "body": ""},
    {"status": 200, "body": "<html>login</html>", "ctype": "text/html"},
    {"status": 200, "body": "{}"}, {"status": 200, "body": "null"}, {"status": 200, "body": ""},
    {"status": 200, "body": "[1]"}, {"status": 200, "body": '[{"name":"no id"}]'},
    {"status": 200, "body": '[{"id":"1","name":null}]'},
    {"status": 302, "body": "", "headers": {"Location": "/api/peers"}}])
@pytest.mark.parametrize("path", ["/api/groups", "/api/networks$", "/api/policies"])
def test_req_p_20_strange_answer(run, applied, desired, answer, path):
    desired["groups"]["new"] = {}
    applied.fail("GET", path, **answer)
    refused(run("apply", desired), applied)


def test_req_p_20_network_without_resources(run, applied, desired):
    applied.add_network("by-hand")
    result = run("apply", desired)
    assert result.code == 0 and result.changed is False
    assert "by-hand" in applied.names("networks")


def test_req_p_20_null_for_a_network_with_resources(run, applied, desired):
    desired["groups"]["new"] = {}
    applied.fail("GET", "/resources$", status=200, body="null")
    refused(run("apply", desired), applied)


@pytest.mark.parametrize("path", [
    "/api/groups$", "/api/peers$", "/api/networks$", "/api/policies$", "/api/accounts$", "/routers$"])
def test_req_p_20_null_elsewhere(run, applied, desired, path):
    desired["groups"]["new"] = {}
    applied.fail("GET", path, status=200, body="null")
    refused(run("apply", desired), applied)


@pytest.mark.parametrize("body", [
    "[]", "{}", '[{"id":"a"}]', '[{"id":"a","settings":[]}]',
    '[{"id":"a","settings":{}},{"id":"b","settings":{}}]'])
def test_req_p_20_strange_account(run, applied, desired, body):
    desired["settings"] = {"peer_login_expiration": 7200}
    applied.fail("GET", "/api/accounts", status=200, body=body)
    refused(run("apply", desired), applied)


def test_req_p_20_timeout(run, applied, desired, monkeypatch):
    monkeypatch.setattr(na, "TIMEOUT", 0.2)
    applied.fail("GET", "/api/policies", delay=0.6)
    refused(run("apply", desired), applied)


def test_req_p_20_nobody_listens(run, fake, desired, monkeypatch):
    monkeypatch.setattr(na, "TIMEOUT", 0.2)  # some systems drop the packet instead of refusing
    result = run("apply", desired, url="http://127.0.0.1:1")
    refused(result, fake)


def test_req_p_5_redirect_does_not_take_the_token_along(run, fake, desired):
    from fake_netbird import FakeNetbird
    with FakeNetbird() as other:
        fake.fail("GET", "/api/groups", status=302, body="",
                  headers={"Location": other.url + "/api/groups"})
        refused(run("apply", desired), fake)
        assert other.requests == []


def test_req_p_27_stops_in_the_middle(run, fake, desired):
    fake.fail("POST", ".", nth=3)
    result = run("apply", desired)
    assert result.code == 1 and result.changed is True
    assert len(fake.writes()) == 3
    assert result.counts == (2, 0, 0)
    for name in ("gw", "servers", "boom"):
        assert name in result.comment
    again = run("apply", desired)
    assert again.code == 0 and again.counts == (7, 0, 0)
    assert run("apply", desired).changed is False


def test_req_p_3_first_change_fails(run, fake, desired):
    fake.fail("POST", ".")
    result = run("apply", desired)
    assert result.code == 1 and result.changed is False and result.counts == (0, 0, 0)


@pytest.mark.parametrize("body", ["{}", "[]", "null", "oops"])
def test_req_p_27_created_without_id(run, fake, desired, body):
    fake.fail("POST", "/api/groups", status=200, body=body)
    result = run("apply", desired)
    assert result.code == 1 and len(fake.writes()) == 1


# --- output ---

def test_req_p_2_one_json_object_with_all_keys(run, fake, desired):
    for result in (run("plan", desired), run("apply", desired), run("apply", desired),
                   run("apply", "not json"), run("apply", desired, token=" ")):
        assert set(result.json) == {"changed", "comment", "create", "update", "delete"}
        assert result.stdout.count("\n") == 1


def test_req_p_2_list_is_on_stderr_and_cut(run, fake, desired):
    result = run("plan", fill(desired, 12))
    lines = [x for x in result.stderr.splitlines() if x.startswith("create resource")]
    assert len(lines) == 11 and lines[-1].endswith("... and 5 more")


def test_req_p_2_wrong_arguments(capsys):
    assert na.main(["apply"]) == 1
    assert '"changed": false' in capsys.readouterr().out


def test_req_p_3_exception_is_not_a_traceback(run, fake, desired, monkeypatch):
    def broken(*args):
        raise RuntimeError("bad thing " + TOKEN)
    monkeypatch.setattr(na, "diff", broken)
    result = run("apply", desired)
    refused(result, fake)
    assert "RuntimeError" in result.comment
    assert TOKEN not in result.stdout + result.stderr
    assert "Traceback" not in result.stderr


def test_req_p_5_token_is_never_printed(run, fake, desired):
    fake.fail("GET", "/api/groups", body='{"message":"Authorization: Token %s"}' % TOKEN)
    result = run("apply", desired)
    assert result.code == 1
    assert TOKEN not in result.stdout + result.stderr
    assert "Authorization" in result.comment


def test_req_p_5_token_cut_by_the_length_limit(run, fake, desired):
    for padding in range(260, 300, 7):
        fake.fail("GET", "/api/groups", body='{"message":"%s%s"}' % ("x" * padding, TOKEN))
        result = run("apply", desired)
        assert result.code == 1
        assert TOKEN[:6] not in result.stdout + result.stderr
        fake.failures.clear()


@pytest.mark.parametrize("token", [None, "", " \n", "two words", "line\nbreak"])
def test_req_p_5_bad_token_file(run, fake, desired, token):
    result = run("apply", desired, token=token)
    refused(result, fake)
    assert fake.requests == [] and "token" in result.comment
    if token and token.strip():
        assert token not in result.stdout + result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read everything")
def test_req_p_5_unreadable_token_file(run, fake, desired, tmp_path):
    (tmp_path / "token").write_text(TOKEN)
    (tmp_path / "token").chmod(0)
    refused(run("apply", desired, token=None), fake)


class Stdin:
    def __init__(self, data):
        self.buffer = io.BytesIO(data)


def test_req_p_4_desired_state_from_stdin(fake, desired, tmp_path, capsys, monkeypatch):
    (tmp_path / "token").write_text(TOKEN)
    desired["networks"]["net"]["description"] = "Сервери"
    arguments = ["--desired", "-", "--token-file", str(tmp_path / "token"), "--url", fake.url]
    data = json.dumps(desired, ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr("sys.stdin", Stdin(data))
    assert na.main(["apply"] + arguments) == 0
    assert fake.by_name("networks", "net")["description"].startswith("Сервери")
    for broken in (b"", b"{", b"\xff"):
        monkeypatch.setattr("sys.stdin", Stdin(broken))
        capsys.readouterr()
        assert na.main(["plan"] + arguments) == 1
        assert "stdin is not valid JSON" in capsys.readouterr().out


def test_desired_file_missing(fake, tmp_path, capsys):
    (tmp_path / "token").write_text(TOKEN)
    assert na.main(["plan", "--desired", str(tmp_path / "none"), "--token-file",
                    str(tmp_path / "token"), "--url", fake.url]) == 1
    assert "none" in capsys.readouterr().out


# --- token expiry ---

def expires_in(days):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + days * 86400 + 60))


def test_req_p_28_warns(run, applied, desired):
    applied.tokens[0]["expiration_date"] = expires_in(10)
    result = run("apply", desired)
    assert result.code == 0 and not result.changed
    assert result.comment.startswith("WARNING") and "10 days" in result.comment


def test_req_p_28_silent_when_far(run, applied, desired):
    applied.tokens[0]["expiration_date"] = expires_in(31)
    assert "token" not in run("apply", desired).comment


def test_req_p_28_takes_the_token_used_last(run, applied, desired):
    applied.tokens.append({"id": "t2", "name": "old", "expiration_date": expires_in(1),
                           "last_used": "2025-01-01T00:00:00Z"})
    applied.tokens.append({"id": "t3", "name": "never used", "expiration_date": expires_in(1)})
    assert "token" not in run("apply", desired).comment


@pytest.mark.parametrize("how", ["tokens", "users", "none", "garbage"])
def test_req_p_28_unknown_expiry_does_not_stop(run, applied, desired, how):
    if how == "none":
        applied.tokens = []
    elif how == "garbage":
        applied.tokens[0]["expiration_date"] = "soon"
    else:
        applied.fail("GET", "/tokens" if how == "tokens" else "/api/users$")
    result = run("apply", desired)
    assert result.code == 0 and "expiry" in result.comment


# --- scale ---

def test_scale_1200_resources(run, fake, desired):
    nid = fake.add_network("net", na.describe("", "Managed by Salt"))
    group = fake.add_group("servers")
    fill(desired, 1200)
    for item in desired["networks"]["net"]["resources"]:
        rid = fake.new_id("r")
        fake.resources[rid] = {"id": rid, "net": nid, "name": item["name"], "enabled": True,
                               "address": fake.stored_address(item["address"]),
                               "description": "Managed by Salt"}
        fake.groups[group]["resources"].append({"id": rid, "type": "host"})
    # answering "which groups hold this resource" is quadratic in the fake, so fix the answer
    fake.resource_groups = lambda rid: [group]
    assert run("apply", desired).code == 0
    fake.requests.clear()
    start = time.monotonic()
    assert run("plan", desired).changed is False
    assert time.monotonic() - start < 5
    fill(desired, 1, "net", start=77)
    desired["networks"]["net"]["resources"][-1]["name"] = "one-more"
    assert run("apply", desired).counts == (1, 0, 0)
    assert [w[0] for w in fake.writes()] == ["POST"]
