"""Name server entries of the panel: REQ-P-53, REQ-P-54."""
import copy

import pytest

import netbird_apply as na

MARK = "Managed by Salt"
WARNING = "WARNING: name server entry"


@pytest.fixture
def desired(desired):
    desired["nameservers"] = {"dns": {
        "description": "DNS on the gateways", "groups": ["users"],
        "servers": [{"peer": "gw1", "port": 10053}, {"peer": "gw2", "port": 10053}]}}
    return desired


@pytest.fixture
def gateways(fake):
    fake.add_peer("gw1", "100.64.0.11")
    fake.add_peer("gw2", "100.64.0.12")
    return fake


def dns(desired):
    return desired["nameservers"]["dns"]


def errors(desired):
    return na.validate(desired)[1]


def entry(fake, name="dns"):
    return fake.by_name("nameservers", name)


def servers(fake, name="dns"):
    return [(s["ip"], s["port"]) for s in entry(fake, name)["nameservers"]]


def dns_writes(fake):
    return [r for r in fake.writes() if "/dns/" in r[1]]


# --- validation ---------------------------------------------------------------------------


def test_req_p_53_accepts_and_defaults(desired):
    assert errors(desired) == []
    desired["nameservers"] = {"short": {"servers": [{"ip": "192.0.2.53"}], "groups": ["users"]}}
    out, found = na.validate(desired)
    assert found == []
    assert out["nameservers"]["short"] == {
        "description": "", "enabled": True, "adopt": False, "domains": [], "search_domains": False,
        "groups": ["users"], "servers": [{"peer": None, "ip": "192.0.2.53", "port": 53}]}


@pytest.mark.parametrize("change, words", [
    ({"servers": []}, "1 to 3 servers"),
    ({"servers": [{"ip": "192.0.2.%d" % i} for i in range(4)]}, "1 to 3 servers"),
    ({"servers": "gw1"}, "servers must be of type list"),
    ({"servers": [{"port": 53}]}, "either peer or ip"),
    ({"servers": [{"peer": "gw1", "ip": "192.0.2.1"}]}, "either peer or ip"),
    ({"servers": [{"ip": "gw1.example.org"}]}, "is not an IP address"),
    ({"servers": [{"ip": "192.0.2.0/24"}]}, "is not an IP address"),
    ({"servers": [{"ip": 5}]}, "is not an IP address"),
    ({"servers": [{"ip": "192.0.2.1", "port": 0}]}, "port must be between"),
    ({"servers": [{"ip": "192.0.2.1", "port": "53"}]}, "port must be of type"),
    ({"servers": [{"ip": "192.0.2.1"}, {"ip": "192.0.2.1", "port": 53}]}, "listed twice"),
    ({"servers": [{"ip": "2001:db8::1"}, {"ip": "2001:DB8:0::1"}]}, "listed twice"),
    ({"servers": [{"peer": "gw1"}, {"peer": "gw1"}]}, "listed twice"),
    ({"servers": [{"ip": "192.0.2.1", "type": "udp"}]}, "unknown key"),
    ({"groups": []}, "groups must not be empty"),
    ({"groups": ["nobody"]}, "nobody"),
    ({"domains": ["*.example.org"]}, "is not a lower-case domain"),
    ({"domains": ["Example.org"]}, "is not a lower-case domain"),
    ({"domains": ["192.0.2.1"]}, "is not a lower-case domain"),
    ({"domains": "example.org"}, "domains must be of type list"),
    ({"search_domains": True}, "search_domains needs domains"),
    ({"primary": True}, "unknown key"),
])
def test_req_p_53_rejects(desired, change, words):
    dns(desired).update(change)
    assert any("name server entry 'dns'" in e and words in e for e in errors(desired)), errors(desired)


@pytest.mark.parametrize("key", ["servers", "groups"])
def test_req_p_53_rejects_missing_key(desired, key):
    del dns(desired)[key]
    assert any("dns" in e and "%r is missing" % key in e for e in errors(desired))


def test_req_p_53_name_has_at_most_40_characters(desired):
    desired["nameservers"] = {"x" * 40: dns(desired)}
    assert errors(desired) == []
    desired["nameservers"] = {"x" * 41: next(iter(desired["nameservers"].values()))}
    assert any("40 characters" in e for e in errors(desired))


def test_req_p_53_desired_and_absent(desired):
    desired["absent"] = {"nameservers": ["dns"]}
    assert any("also desired" in e for e in errors(desired))


# --- the panel ----------------------------------------------------------------------------


def test_req_p_53_creates_with_the_addresses_of_the_peers(run, gateways, desired):
    result = run("apply", desired)
    assert result.code == 0, result.comment
    assert servers(gateways) == [("100.64.0.11", 10053), ("100.64.0.12", 10053)]
    found = entry(gateways)
    assert found["description"] == "DNS on the gateways | " + MARK
    assert found["primary"] is True and found["domains"] == [] and found["enabled"] is True
    assert found["groups"] == [gateways.by_name("groups", "users")["id"]]
    assert WARNING not in result.comment
    gateways.requests.clear()
    again = run("apply", desired)
    assert again.changed is False and gateways.writes() == []


def test_req_p_53_plan_writes_nothing(run, gateways, desired):
    result = run("plan", desired)
    assert "create nameserver dns" in result.stderr and gateways.writes() == []


def test_req_p_53_only_certain_domains(run, gateways, desired):
    dns(desired).update(domains=["example.org", "example.net"], search_domains=True)
    assert run("apply", desired).code == 0
    found = entry(gateways)
    assert found["primary"] is False and found["search_domains_enabled"] is True
    assert sorted(found["domains"]) == ["example.net", "example.org"]


@pytest.mark.parametrize("change", [
    {"description": "other"}, {"enabled": False}, {"groups": ["servers"]},
    {"servers": [{"peer": "gw1", "port": 10053}, {"peer": "gw2", "port": 53}]},
    {"servers": [{"peer": "gw1", "port": 10053}, {"ip": "192.0.2.53"}]},
    {"domains": ["example.org"]}, {"domains": ["example.org"], "search_domains": True}])
def test_req_p_53_each_field_gives_one_update(run, gateways, desired, change):
    run("apply", desired)
    gateways.requests.clear()
    dns(desired).update(change)
    result = run("apply", desired)
    assert result.counts == (0, 1, 0), result.comment
    assert [r[0] for r in gateways.writes()] == ["PUT"]
    assert run("apply", desired).changed is False


def test_req_p_30_order_of_servers_groups_and_domains(run, gateways, desired):
    dns(desired).update(domains=["a.example.org", "b.example.org"], groups=["users", "servers"])
    run("apply", desired)
    found = entry(gateways)
    for key in ("nameservers", "groups", "domains"):
        found[key].reverse()
    assert run("apply", desired).changed is False


def test_req_p_53_new_address_of_a_gateway_is_followed(run, gateways, desired):
    run("apply", desired)
    gateways.by_name("peers", "gw1")["ip"] = "100.64.7.7"
    assert run("apply", desired).counts == (0, 1, 0)
    assert ("100.64.7.7", 10053) in servers(gateways)


def test_req_p_53_unregistered_peer_skips_the_entry(run, fake, desired):
    fake.add_peer("gw1", "100.64.0.11")
    result = run("apply", desired)
    assert result.code == 0 and entry(fake) is None
    assert "name server entry 'dns': peer 'gw2' is not registered, skipped" in result.comment


def test_req_p_53_renamed_peer_leaves_the_entry_as_it_is(run, gateways, desired):
    run("apply", desired)
    before = copy.deepcopy(entry(gateways))
    gateways.by_name("peers", "gw2")["name"] = "renamed"
    dns(desired)["enabled"] = False
    result = run("apply", desired)
    assert result.changed is False and "gw2" in result.comment and entry(gateways) == before


def test_req_p_18_two_peers_with_the_name(run, gateways, desired):
    gateways.add_peer("gw1", "100.64.0.99")
    result = run("apply", desired)
    assert result.code == 1 and "more than one" in result.comment and gateways.writes() == []


def test_req_p_20_peer_without_an_address(run, gateways, desired):
    gateways.by_name("peers", "gw1")["ip"] = ""
    result = run("apply", desired)
    assert result.code == 1 and "no address" in result.comment and gateways.writes() == []


def test_req_p_20_strange_name_server_list(run, gateways, desired):
    for body in ("null", "{}", '[{"id": "x"}]', '[{"id": "x", "name": "a", "nameservers": [5]}]'):
        gateways.fail("GET", "/dns/nameservers", body=body, status=200)
        result = run("apply", desired)
        assert result.code == 1 and gateways.writes() == [], body


# --- ownership ----------------------------------------------------------------------------


def test_req_p_11_unmanaged_entry_is_left_alone(run, gateways, desired):
    gid = gateways.add_group("staff")
    gateways.add_nameserver("by-hand", [("192.0.2.1", 53)], [gid])
    before = copy.deepcopy(entry(gateways, "by-hand"))
    assert run("apply", desired).code == 0
    assert entry(gateways, "by-hand") == before


def test_req_p_12_same_name_needs_adopt(run, gateways, desired):
    gid = gateways.add_group("users")
    gateways.add_nameserver("dns", [("192.0.2.1", 53)], [gid])
    result = run("apply", desired)
    assert result.code == 1 and "adopt: true" in result.comment and gateways.writes() == []
    dns(desired)["adopt"] = True
    assert run("apply", desired).code == 0
    assert entry(gateways)["description"].endswith(MARK) and len(servers(gateways)) == 2


def test_req_p_11_managed_entry_that_left_the_pillar(run, gateways, desired):
    run("apply", desired)
    del desired["nameservers"]
    assert run("apply", desired).counts == (0, 0, 1)
    assert gateways.nameservers == {}


def test_req_p_13_absent_deletes_an_unmanaged_entry(run, gateways, desired):
    gid = gateways.add_group("staff")
    gateways.add_nameserver("old", [("192.0.2.1", 53)], [gid])
    desired["absent"] = {"nameservers": ["old", "never-existed"]}
    assert run("apply", desired).code == 0
    assert gateways.names("nameservers") == ["dns"]


def test_req_p_26_order(run, gateways, desired):
    run("apply", desired)
    writes = [(m, p.split("/")[2]) for m, p, _ in gateways.writes()]
    assert writes.index(("POST", "dns")) > max(i for i, w in enumerate(writes)
                                               if w == ("POST", "policies"))
    # The panel does not delete a group that an entry still uses.
    gateways.requests.clear()
    desired["policies"]["access"]["rules"][0]["sources"] = ["gw"]
    del desired["nameservers"], desired["groups"]["users"]
    desired["absent"] = {"groups": ["users"]}
    result = run("apply", desired)
    assert result.code == 0, result.comment
    deletes = [p.split("/")[2] for m, p, _ in gateways.writes() if m == "DELETE"]
    assert deletes == ["dns", "groups"]


def test_req_p_22_entries_count_as_deletes(run, gateways, desired):
    run("apply", desired)
    gid = gateways.by_name("groups", "users")["id"]
    for i in range(11):
        gateways.add_nameserver("m%d" % i, [("192.0.2.1", 53)], [gid], MARK, ["example.org"])
    gateways.requests.clear()
    result = run("apply", desired)
    assert result.code == 1 and "of type nameserver" in result.comment and gateways.writes() == []


# --- one server for everything ------------------------------------------------------------


def test_req_p_54_one_server_for_every_name(run, gateways, desired):
    dns(desired)["servers"].pop()
    for mode in ("plan", "apply", "plan"):
        comment = run(mode, desired).comment
        assert comment.startswith(WARNING + " 'dns' has only one server"), comment


@pytest.mark.parametrize("change", [{"domains": ["example.org"]}, {"enabled": False}])
def test_req_p_54_no_warning(run, gateways, desired, change):
    dns(desired)["servers"].pop()
    dns(desired).update(change)
    assert WARNING not in run("apply", desired).comment


def test_req_p_54_two_names_for_one_address(run, gateways, desired):
    dns(desired)["servers"] = [{"peer": "gw1"}, {"ip": "100.64.0.11"}]
    assert run("apply", desired).comment.startswith(WARNING)
    assert servers(gateways) == [("100.64.0.11", 53)]


def test_req_p_53_requests_only_name_servers_below_dns(run, gateways, desired):
    run("apply", desired)
    assert dns_writes(gateways) and all(
        p.startswith("/api/dns/nameservers") for _, p, _ in gateways.requests if "/dns" in p)
