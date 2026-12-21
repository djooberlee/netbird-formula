"""Validation of desired.json: pure, no HTTP."""
import pytest

import netbird_apply as na


def errors(desired):
    return na.validate(desired)[1]


def has(desired, *words):
    found = errors(desired)
    assert any(all(w in e for w in words) for e in found), found


def res(desired):
    return desired["networks"]["net"]["resources"]


def rule(desired):
    return desired["policies"]["access"]["rules"][0]


def test_req_p_24_accepts_base(desired):
    assert errors(desired) == []


def test_req_p_24_defaults(desired):
    out = na.validate(desired)[0]
    assert out["networks"]["net"]["routers"][0]["metric"] == 9999
    assert out["networks"]["net"]["routers"][0]["masquerade"] is True
    assert out["networks"]["net"]["resources"][0]["enabled"] is True
    assert out["policies"]["access"]["enabled"] is True
    assert out["limits"] == {"max_delete": 25, "max_delete_percent": 20,
                             "percent_min_objects": 10,
                             "allow_mass_delete": False, "token_warn_days": 30,
                             "min_prefix": 8}


@pytest.mark.parametrize("address", [
    "198.51.100.9", "198.51.100.9/32", "198.51.100.8/29", "a.example.org", "*.a.example.org",
    "xn--e1afmkfd.example.org", "localhost"])
def test_req_p_24_accepts_address(desired, address):
    res(desired)[0]["address"] = address
    assert errors(desired) == []


@pytest.mark.parametrize("address", [
    "300.1.1.1", "10.0.0.0/33", "exa mple.com", "", "10.0.0.1/24", "Example.org", "*.", "*",
    "a.*.example.org", "2001:db8::1", "2001:db8::/32", "-a.example.org", "a..example.org", None, 5,
    "example.org\n", "10.0.0", "1.2.3.4.5", "https://example.org", "a" * 64 + ".example.org"])
def test_req_p_24_rejects_address(desired, address):
    res(desired)[0]["address"] = address
    has(desired, "git.example.org", "address")


def test_req_p_24_accepts_group_all_and_external(desired):
    desired["external_groups"] = ["staff"]
    rule(desired)["sources"] = ["All", "staff"]
    assert errors(desired) == []


@pytest.mark.parametrize("version", [None, 0, 2, "1", True])
def test_req_p_24_rejects_schema_version(desired, version):
    desired["schema_version"] = version
    has(desired, "schema_version")


@pytest.mark.parametrize("value", [-1, "10", True, None, 1.5])
def test_req_p_22_rejects_percent_min_objects(desired, value):
    desired["limits"] = {"percent_min_objects": value}
    has(desired, "limits", "percent_min_objects")


@pytest.mark.parametrize("value", [None, [], "x", 1])
def test_req_p_24_rejects_non_object(value):
    assert errors(value)


@pytest.mark.parametrize("key", ["groups", "networks", "policies"])
def test_req_p_24_rejects_missing_section(desired, key):
    del desired[key]
    has(desired, key)


@pytest.mark.parametrize("key,value", [
    ("groups", []), ("networks", []), ("policies", "x"), ("limits", []), ("settings", []),
    ("absent", []), ("keep_out", "192.0.2.1"), ("external_groups", {}), ("keep_out", ["x"]),
    ("managed_marker", ""), ("managed_marker", "  "), ("managed_marker", 1), ("surprise", 1),
    ("token", "secret-value")])
def test_req_p_24_rejects_bad_section(desired, key, value):
    desired[key] = value
    has(desired, key)
    assert "secret-value" not in str(errors(desired))


def test_req_p_24_unknown_keys_everywhere(desired):
    desired["networks"]["net"]["resourses"] = []
    res(desired)[0]["adress"] = "x"
    rule(desired)["source"] = []
    desired["networks"]["net"]["routers"][0]["peer_group"] = "gw"
    desired["limits"] = {"max_deletes": 1}
    desired["absent"] = {"peers": []}
    desired["groups"]["gw"] = {"peer": []}
    for key in ("resourses", "adress", "'source'", "peer_group", "max_deletes", "peers", "'peer'"):
        has(desired, key)


@pytest.mark.parametrize("key", ["name", "address", "groups"])
def test_req_p_24_rejects_missing_resource_key(desired, key):
    del res(desired)[0][key]
    has(desired, key)


@pytest.mark.parametrize("value", ["latest", "true", 1, None, 0])
def test_req_p_24_rejects_non_boolean(desired, value):
    res(desired)[0]["enabled"] = value
    rule(desired)["bidirectional"] = value
    desired["policies"]["access"]["enabled"] = value
    desired["networks"]["net"]["routers"][0]["masquerade"] = value
    desired["limits"] = {"allow_mass_delete": value}
    assert len(errors(desired)) == 5


def test_req_p_24_unknown_group(desired):
    res(desired)[0]["groups"] = ["nope1"]
    rule(desired)["sources"] = ["nope2"]
    rule(desired)["destinations"] = ["nope3"]
    desired["networks"]["net"]["routers"][0]["peer_groups"] = ["nope4"]
    for name in ("nope1", "nope2", "nope3", "nope4"):
        has(desired, name)


def test_req_p_24_reports_all_errors_at_once(desired):
    res(desired)[0]["address"] = "bad address"
    res(desired)[1]["groups"] = ["nope"]
    rule(desired)["protocol"] = "http"
    assert len(errors(desired)) == 3


def test_req_p_24_resource_names_unique_in_panel(desired):
    desired["networks"]["other"] = {"resources": [
        {"name": "lan", "address": "198.51.100.77", "groups": ["servers"]}]}
    has(desired, "lan", "more than once")


@pytest.mark.parametrize("twin", ["198.51.100.1", "198.51.100.1/32"])
def test_req_p_33_duplicate_address(desired, twin):
    res(desired).append({"name": "twin", "address": twin, "groups": ["servers"]})
    has(desired, "198.51.100.1", "git.example.org", "twin")


def test_req_p_33_same_address_in_two_networks_is_fine(desired):
    desired["networks"]["other"] = {"resources": [
        {"name": "twin", "address": "198.51.100.1", "groups": ["servers"]}]}
    assert errors(desired) == []


@pytest.mark.parametrize("name", ["", " a", "a ", "a\nb", "a" * 256, 5, None])
def test_req_p_41_rejects_names(desired, name):
    res(desired)[0]["name"] = name
    assert errors(desired)


def test_req_p_41_rejects_names_of_other_types(desired):
    desired["groups"]["g "] = {}
    desired["networks"]["n "] = {}
    desired["policies"]["p "] = desired["policies"]["access"]
    assert len(errors(desired)) == 3


def test_req_p_41_accepts_255_characters(desired):
    res(desired)[0]["name"] = "a" * 255
    assert errors(desired) == []


def test_req_p_16_group_all(desired):
    desired["groups"]["All"] = {}
    has(desired, "All")
    del desired["groups"]["All"]
    desired["absent"] = {"groups": ["All"]}
    has(desired, "All")


def test_req_p_13_desired_and_absent(desired):
    desired["absent"] = {"groups": ["gw"], "networks": ["net"], "policies": ["access"]}
    assert len(errors(desired)) == 3


def test_req_p_14_group_is_both_managed_and_external(desired):
    desired["external_groups"] = ["gw"]
    has(desired, "gw", "external_groups")


@pytest.mark.parametrize("router", [
    {}, {"peer": "p", "peer_groups": ["gw"]}, {"peer_groups": []}, {"peer": ""},
    {"peer_groups": ["gw"], "metric": 0}, {"peer_groups": ["gw"], "metric": 10000},
    {"peer_groups": ["gw"], "metric": True}, {"peer_groups": ["gw"], "metric": "1"}])
def test_req_p_24_rejects_router(desired, router):
    desired["networks"]["net"]["routers"] = [router]
    has(desired, "router")


def test_req_p_24_rejects_duplicate_router(desired):
    desired["networks"]["net"]["routers"] = [{"peer_groups": ["gw", "users"]},
                                             {"peer_groups": ["users", "gw"]}]
    has(desired, "router", "more than once")


@pytest.mark.parametrize("change", [
    {"ports": [80], "protocol": "all"}, {"ports": [80], "protocol": "icmp"},
    {"port_ranges": [{"start": 1, "end": 2}], "protocol": "all"},
    {"ports": [80], "port_ranges": [{"start": 1, "end": 2}], "protocol": "tcp"},
    {"ports": [0], "protocol": "tcp"}, {"ports": ["x"], "protocol": "tcp"},
    {"ports": [65536], "protocol": "tcp"}, {"ports": [True], "protocol": "tcp"},
    {"port_ranges": [{"start": 5, "end": 2}], "protocol": "tcp"},
    {"port_ranges": [{"start": 5}], "protocol": "tcp"}, {"port_ranges": ["1-2"], "protocol": "tcp"},
    {"action": "allow"}, {"protocol": "TCP"}, {"sources": []}, {"destinations": "servers"}])
def test_req_p_34_rejects_rule(desired, change):
    rule(desired).update(change)
    has(desired, "access")


@pytest.mark.parametrize("key", ["name", "action", "bidirectional", "protocol", "sources",
                                 "destinations"])
def test_req_p_34_rejects_missing_rule_key(desired, key):
    del rule(desired)[key]
    has(desired, key)


def test_req_p_34_exactly_one_rule(desired):
    policy = desired["policies"]["access"]
    policy["rules"] = policy["rules"] * 2
    has(desired, "access", "one rule")
    policy["rules"] = []
    has(desired, "access", "one rule")
    del policy["rules"]
    has(desired, "access", "rules")
    policy["adopt"] = True
    assert errors(desired) == []


@pytest.mark.parametrize("settings", [
    {"peer_login_expiratoin": 1}, {"embedded_idp_enabled": True}, {"local_auth_disabled": True},
    {"peer_expose_groups": []}, {"ipv6_enabled_groups": []},
    {"extra": {"network_traffic_logs_groups": []}}, {"extra": {"x": True}}, {"extra": []},
    {"peer_login_expiration": "86400"}, {"peer_login_expiration": True},
    {"jwt_groups_enabled": "yes"}, {"jwt_allow_groups": "x"}])
def test_req_p_36_rejects_settings(desired, settings):
    desired["settings"] = settings
    has(desired, "settings")


def test_req_p_36_accepts_settings(desired):
    desired["settings"] = {"peer_login_expiration": 3600, "jwt_allow_groups": ["a"],
                           "extra": {"user_approval_required": True}}
    assert errors(desired) == []


def test_req_p_24_invalid_never_reaches_the_panel(run, fake, desired):
    res(desired)[0]["address"] = "bad address"
    result = run("apply", desired)
    assert result.code == 1 and not result.changed
    assert "git.example.org" in result.comment
    assert fake.requests == []


@pytest.mark.parametrize("address", ["0.0.0.0/0", "0.0.0.0/1", "128.0.0.0/1", "10.0.0.0/7"])
def test_req_p_29_rejects_short_prefix(desired, address):
    res(desired)[0]["address"] = address
    has(desired, "git.example.org", "min_prefix", "exit node")


@pytest.mark.parametrize("address", ["10.0.0.0/8", "198.51.100.0/24", "192.0.2.1"])
def test_req_p_29_accepts_default_prefix(desired, address):
    res(desired)[0]["address"] = address
    assert errors(desired) == []


def test_req_p_29_min_prefix_can_be_changed(desired):
    desired["limits"] = {"min_prefix": 16}
    res(desired)[0]["address"] = "10.0.0.0/12"
    has(desired, "git.example.org", "min_prefix 16")
    desired["limits"] = {"min_prefix": 1}
    res(desired)[0]["address"] = "0.0.0.0/1"
    assert errors(desired) == []
    assert na.validate(desired)[0]["limits"]["min_prefix"] == 1


def test_req_p_29_zero_is_an_error_with_any_limit(desired):
    res(desired)[0]["address"] = "0.0.0.0/0"
    for value in (1, 8, 32):
        desired["limits"] = {"min_prefix": value}
        has(desired, "git.example.org", "exit node")


@pytest.mark.parametrize("value", [0, 33, -1, "8", True, None, 1.5])
def test_req_p_29_rejects_bad_min_prefix(desired, value):
    desired["limits"] = {"min_prefix": value}
    has(desired, "limits", "min_prefix")


def test_req_p_29_default(desired):
    assert na.validate(desired)[0]["limits"]["min_prefix"] == 8


def test_req_p_29_without_keep_out_never_reaches_the_panel(run, fake, desired):
    desired.pop("keep_out", None)
    res(desired)[0]["address"] = "0.0.0.0/0"
    result = run("apply", desired)
    assert result.code == 1 and not result.changed
    assert "exit node" in result.comment
    assert fake.requests == []
