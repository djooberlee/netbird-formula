"""What the script decides to change, seen through the fake panel."""
import copy
import ipaddress

import pytest

from conftest import MARK

import netbird_apply as na


def net(desired):
    return desired["networks"]["net"]


def rule(desired):
    return desired["policies"]["access"]["rules"][0]


def big(desired, count=30):
    """Enough resources that one delete stays under max_delete_percent."""
    net(desired)["resources"] += [
        {"name": "h%02d" % i, "address": "198.51.100.%d" % (i + 100), "groups": ["servers"]}
        for i in range(count)]
    return desired


def kinds(requests):
    return [(m, p.strip("/").split("/")[3 if "/resources" in p or "/routers" in p else 1])
            for m, p, _ in requests]


def test_req_p_26_creates_in_order(run, fake, desired):
    desired["settings"] = {"peer_login_expiration": 7200}
    result = run("apply", desired)
    assert result.code == 0 and result.changed
    assert result.counts == (9, 1, 0)
    assert kinds(fake.writes()) == (
        [("POST", "groups")] * 3 + [("POST", "networks"), ("POST", "routers")]
        + [("POST", "resources")] * 3 + [("POST", "policies"), ("PUT", "accounts")])


def test_req_p_10_marker(applied):
    assert applied.by_name("networks", "net")["description"] == "Servers | " + MARK
    assert applied.by_name("resources", "lan")["description"] == MARK
    assert applied.by_name("policies", "access")["description"] == MARK


def test_req_p_26_created_content(applied):
    servers = applied.by_name("groups", "servers")["id"]
    policy = applied.by_name("policies", "access")
    assert policy["rules"][0]["destinations"] == [servers]
    assert policy["rules"][0]["sources"] == [applied.by_name("groups", "users")["id"]]
    assert applied.resource_groups(applied.by_name("resources", "lan")["id"]) == [servers]
    router = next(iter(applied.routers.values()))
    assert router["peer_groups"] == [applied.by_name("groups", "gw")["id"]]
    assert (router["metric"], router["masquerade"], router["enabled"]) == (9999, True, True)


def test_req_p_6_and_g_1_second_run(run, applied, desired):
    result = run("apply", desired)
    assert (result.code, result.changed, result.counts) == (0, False, (0, 0, 0))
    assert applied.writes() == []


def test_req_p_1_plan_only_reads(run, fake, desired):
    result = run("plan", desired)
    assert result.code == 0 and result.changed
    assert fake.requests and fake.writes() == []


def test_req_p_4_plan_equals_apply(run, fake, desired):
    plan, done = run("plan", desired), run("apply", desired)
    assert plan.counts == done.counts
    assert plan.stderr == done.stderr


CHANGES = {
    "network description": lambda d: net(d).update(description="Other"),
    "router metric": lambda d: net(d)["routers"][0].update(metric=5),
    "router masquerade": lambda d: net(d)["routers"][0].update(masquerade=False),
    "router enabled": lambda d: net(d)["routers"][0].update(enabled=False),
    "resource address": lambda d: net(d)["resources"][0].update(address="198.51.100.2"),
    "resource enabled": lambda d: net(d)["resources"][0].update(enabled=False),
    "resource groups": lambda d: net(d)["resources"][0].update(groups=["servers", "users"]),
    "resource description": lambda d: net(d)["resources"][0].update(description="x"),
    "policy description": lambda d: d["policies"]["access"].update(description="x"),
    "policy enabled": lambda d: d["policies"]["access"].update(enabled=False),
    "rule name": lambda d: rule(d).update(name="x"),
    "rule enabled": lambda d: rule(d).update(enabled=False),
    "rule action": lambda d: rule(d).update(action="drop"),
    "rule bidirectional": lambda d: rule(d).update(bidirectional=True),
    "rule protocol": lambda d: rule(d).update(protocol="tcp"),
    "rule ports": lambda d: rule(d).update(protocol="tcp", ports=[22, 80]),
    "rule port_ranges": lambda d: rule(d).update(protocol="tcp", port_ranges=[{"start": 1, "end": 9}]),
    "rule sources": lambda d: rule(d).update(sources=["users", "gw"]),
    "rule destinations": lambda d: rule(d).update(destinations=["All"]),
    "setting": lambda d: d.update(settings={"peer_login_expiration": 3600}),
    "setting extra": lambda d: d.update(settings={"extra": {"user_approval_required": True}}),
}


@pytest.mark.parametrize("what", sorted(CHANGES))
def test_req_p_4_one_field_gives_one_update(run, applied, desired, what):
    CHANGES[what](desired)
    result = run("apply", desired)
    assert (result.code, result.counts) == (0, (0, 1, 0)), result.comment
    assert [w[0] for w in applied.writes()] == ["PUT"]
    applied.requests.clear()
    assert run("apply", desired).changed is False  # the update has really reached the panel


def test_req_p_14_group_peers(run, applied, desired):
    applied.add_peer("gw1")
    applied.add_peer("gw2")
    desired["groups"]["gw"] = {"peers": ["gw2", "gw1"]}
    assert run("apply", desired).counts == (0, 1, 0)
    assert len(applied.by_name("groups", "gw")["peers"]) == 2
    desired["groups"]["gw"] = {"peers": ["gw1", "gw2"]}
    assert run("apply", desired).changed is False
    desired["groups"]["gw"] = {}  # no key: not managed
    assert run("apply", desired).changed is False


def test_req_p_35_foreign_fields_give_no_update(run, applied, desired):
    applied.by_name("policies", "access")["source_posture_checks"] = ["c1"]
    applied.by_name("policies", "access")["rules"][0]["description"] = "by hand"
    applied.by_name("groups", "gw")["peers"].append(applied.add_peer("gw1"))
    applied.settings["dns_domain"] = "vpn.example.org"
    assert run("apply", desired).changed is False


def test_req_p_30_order_does_not_matter(run, fake, desired):
    net(desired)["resources"][0]["groups"] = ["servers", "users"]
    rule(desired).update(protocol="tcp", ports=[80, "22"], sources=["users", "gw"])
    desired["settings"] = {"jwt_allow_groups": ["a", "b"]}
    run("apply", desired)
    net(desired)["resources"][0]["groups"].reverse()
    net(desired)["resources"].reverse()
    rule(desired).update(ports=[22, 80], sources=["gw", "users"])
    desired["settings"]["jwt_allow_groups"].reverse()
    assert run("apply", desired).changed is False


def test_req_p_31_names_are_case_sensitive(run, applied, desired):
    desired["groups"]["GW"] = {}
    assert run("apply", desired).counts == (1, 0, 0)


def test_req_p_33_host_with_prefix_is_equal(run, applied, desired):
    net(desired)["resources"][0]["address"] = "198.51.100.1/32"
    assert applied.by_name("resources", "git.example.org")["address"] == "198.51.100.1/32"
    assert run("apply", desired).changed is False


def test_req_p_11_managed_is_deleted_unmanaged_is_not(run, fake, desired):
    run("apply", big(desired))
    nid = fake.by_name("networks", "net")["id"]
    fake.add_resource(nid, "by-hand", "198.51.100.250")
    other = fake.add_network("other", "somebody's")
    fake.add_router(other, peer_groups=[fake.by_name("groups", "gw")["id"]])
    fake.add_policy("by-hand", [{}])
    removed = net(desired)["resources"].pop()["name"]
    result = run("apply", desired)
    assert result.counts == (0, 0, 1)
    assert fake.by_name("resources", removed) is None
    assert fake.by_name("resources", "by-hand") and fake.by_name("policies", "by-hand")
    assert len(fake.routers) == 2


def test_req_p_10_marker_counts_only_at_the_end(run, applied, desired):
    applied.add_network("by-hand", MARK + " once, now by hand")
    result = run("apply", desired)
    assert (result.code, result.changed) == (0, False)
    assert applied.by_name("networks", "by-hand")


@pytest.mark.parametrize("kind", ["networks", "resources", "policies"])
def test_req_p_12_unmanaged_twin(run, applied, desired, kind):
    name = {"networks": "net", "resources": "lan", "policies": "access"}[kind]
    applied.by_name(kind, name)["description"] = "by hand"
    result = run("apply", desired)
    assert result.code == 1 and name in result.comment and "adopt" in result.comment
    assert applied.writes() == []
    target = net(desired)["resources"][1] if kind == "resources" else desired[kind][name]
    target["adopt"] = True
    assert run("apply", desired).counts == (0, 1, 0)
    assert applied.by_name(kind, name)["description"].endswith(MARK)
    assert run("apply", desired).changed is False


def test_req_p_12_resource_in_another_network(run, applied, desired):
    other = applied.add_network("other")
    applied.add_resource(other, "new", "198.51.100.9")
    net(desired)["resources"].append({"name": "new", "address": "198.51.100.9",
                                      "groups": ["servers"], "adopt": True})
    result = run("apply", desired)
    assert result.code == 1 and "new" in result.comment and "other" in result.comment
    assert applied.writes() == []


def test_req_p_13_absent(run, applied, desired):
    old = applied.add_group("old-group")
    nid = applied.add_network("old-net")
    applied.add_resource(nid, "old-res", "198.51.100.9", [old])
    applied.add_router(nid, peer_groups=[old])
    applied.add_policy("old-pol", [{"sources": [old], "destinations": [old]}])
    desired["absent"] = {"groups": ["old-group", "never"], "networks": ["old-net", "never"],
                         "policies": ["old-pol", "never"]}
    result = run("apply", desired)
    assert result.code == 0, result.comment
    assert result.counts == (0, 0, 5)
    assert kinds(applied.writes()) == [("DELETE", "policies"), ("DELETE", "networks"),
                                       ("DELETE", "groups")]
    assert run("apply", desired).changed is False


def test_req_p_14_groups_are_not_deleted(run, applied, desired):
    desired["groups"]["extra"] = {}
    run("apply", desired)
    del desired["groups"]["extra"]
    assert run("apply", desired).changed is False
    assert applied.by_name("groups", "extra")


@pytest.mark.parametrize("issued", ["jwt", "integration"])
def test_req_p_14_groups_of_identity_provider(run, fake, desired, issued):
    fake.add_group("staff", issued=issued)
    desired["groups"]["staff"] = {}
    result = run("apply", desired)
    assert result.code == 1 and "staff" in result.comment and fake.writes() == []
    del desired["groups"]["staff"]
    desired["absent"] = {"groups": ["staff"]}
    result = run("apply", desired)
    assert result.code == 1 and "staff" in result.comment and fake.writes() == []
    del desired["absent"]
    desired["external_groups"] = ["staff"]
    rule(desired)["sources"] = ["staff"]
    assert run("apply", desired).code == 0


def test_req_p_24_external_group_must_exist(run, fake, desired):
    desired["external_groups"] = ["staff"]
    result = run("apply", desired)
    assert result.code == 1 and "staff" in result.comment and fake.writes() == []


def test_req_p_15_and_16_other_types_untouched(run, fake, desired):
    before = copy.deepcopy((fake.peers, fake.users, fake.by_name("groups", "All")))
    rule(desired)["sources"] = ["All"]
    run("apply", desired)
    assert (fake.peers, fake.users, fake.by_name("groups", "All")) == before
    assert {w[1].split("/")[2] for w in fake.writes()} <= {"groups", "networks", "policies"}


def test_req_p_17_router_not_in_pillar(run, applied, desired):
    desired["limits"] = {"max_delete_percent": 100}
    nid = applied.by_name("networks", "net")["id"]
    extra = applied.add_router(nid, peer=applied.add_peer("gw1"))
    foreign = applied.add_router(applied.add_network("other"), peer=applied.add_peer("gw2"))
    assert run("apply", desired).counts == (0, 0, 1)
    assert extra not in applied.routers and foreign in applied.routers


@pytest.mark.parametrize("kind", ["networks", "policies", "groups"])
def test_req_p_18_ambiguous_name(run, applied, desired, kind):
    if kind == "networks":
        applied.add_network("net")
    elif kind == "policies":
        applied.add_policy("access", [{}])
    else:
        applied.add_group("gw", issued="jwt")
    result = run("apply", desired)
    assert result.code == 1 and "more than one" in result.comment
    assert applied.writes() == []


def test_req_p_18_ambiguous_peer_and_absent(run, applied, desired):
    applied.add_peer("gw1")
    applied.add_peer("gw1")
    assert run("apply", desired).code == 0  # nobody uses the name
    net(desired)["routers"].append({"peer": "gw1"})
    result = run("apply", desired)
    assert result.code == 1 and "gw1" in result.comment
    net(desired)["routers"].pop()
    applied.add_network("old")
    applied.add_network("old")
    desired["absent"] = {"networks": ["old"]}
    result = run("apply", desired)
    assert result.code == 1 and "old" in result.comment
    assert applied.writes() == []


def test_req_p_19_unmanaged_resource_in_a_removed_network(run, applied, desired):
    desired["networks"]["second"] = {"resources": [
        {"name": "r2", "address": "198.51.100.9", "groups": ["servers"]}]}
    desired["limits"] = {"allow_mass_delete": True}
    run("apply", desired)
    applied.add_resource(applied.by_name("networks", "second")["id"], "by-hand", "198.51.100.8")
    del desired["networks"]["second"]
    applied.requests.clear()
    result = run("apply", desired)
    assert result.code == 1 and "by-hand" in result.comment and applied.writes() == []
    desired["absent"] = {"networks": ["second"]}
    assert run("apply", desired).counts == (0, 0, 3)


def test_req_p_25_keep_out(run, fake, desired):
    desired["keep_out"] = ["192.0.2.10", "198.51.100.77"]
    net(desired)["resources"] += [
        {"name": "panel", "address": "192.0.2.10", "groups": ["servers"]},
        {"name": "wide", "address": "198.51.100.0/24", "groups": ["servers"]},
        {"name": "neighbour", "address": "192.0.2.11", "groups": ["servers"]}]
    result = run("apply", desired)
    assert result.code == 0
    assert fake.names("resources") == ["git.example.org", "lan", "neighbour", "site"]
    assert "panel" in result.comment and "wide" in result.comment
    again = run("apply", desired)
    assert again.changed is False and "panel" in again.comment


def test_req_p_25_long_list_is_cut(run, fake, desired):
    desired["keep_out"] = ["198.51.100.77"]
    net(desired)["resources"] += [{"name": "v%02d" % i, "groups": [],
                                   "address": str(ipaddress.ip_network("198.51.100.77/%d" % i,
                                                                       strict=False))}
                                  for i in range(17, 33)]
    comment = run("apply", desired).comment
    assert comment.count("keep_out") == 10 and "and 6 more" in comment


def test_req_p_26_resource_moves_to_another_network(run, fake, desired):
    run("apply", big(desired))
    fake.requests.clear()
    moved = net(desired)["resources"].pop(1)
    desired["networks"]["zone2"] = {"resources": [moved]}
    result = run("apply", desired)
    assert result.code == 0, result.comment
    assert result.counts == (2, 0, 1)
    assert kinds(fake.writes()) == [("POST", "networks"), ("DELETE", "resources"),
                                    ("POST", "resources")]
    assert fake.by_name("resources", "lan")["net"] == fake.by_name("networks", "zone2")["id"]
    assert run("apply", desired).changed is False


def test_req_p_26_name_held_by_an_absent_network(run, fake, desired):
    old = fake.add_network("pilot")
    fake.add_resource(old, "lan", "203.0.113.0/24")
    fake.add_resource(old, "rest", "198.51.100.60")
    assert run("apply", desired).code == 1
    assert fake.writes() == []
    desired["absent"] = {"networks": ["pilot"]}
    result = run("apply", desired)
    assert result.code == 0, result.comment
    assert result.counts == (9, 0, 3)
    assert run("apply", desired).changed is False


def test_req_p_26_deletes_in_reverse_order(run, applied, desired):
    desired["networks"]["second"] = {"routers": [{"peer_groups": ["gw"]}]}
    desired["policies"]["second"] = copy.deepcopy(desired["policies"]["access"])
    desired["limits"] = {"allow_mass_delete": True}
    run("apply", desired)
    applied.requests.clear()
    del desired["networks"]["second"], desired["policies"]["second"], desired["groups"]["users"]
    net(desired)["resources"].pop()
    net(desired)["routers"] = []
    rule(desired)["sources"] = ["gw"]
    desired["absent"] = {"groups": ["users"]}
    assert run("apply", desired).code == 0
    assert kinds(w for w in applied.writes() if w[0] == "DELETE") == [
        ("DELETE", "policies"), ("DELETE", "resources"), ("DELETE", "routers"),
        ("DELETE", "networks"), ("DELETE", "groups")]


def test_req_p_32_missing_peer(run, fake, desired):
    net(desired)["routers"].append({"peer": "later"})
    desired["groups"]["gw"] = {"peers": ["later"]}
    result = run("apply", desired)
    assert result.code == 0 and "later" in result.comment
    assert len(fake.routers) == 1 and len(fake.resources) == 3
    fake.add_peer("later")
    assert run("apply", desired).counts == (1, 1, 0)


def test_req_p_32_renamed_peer_keeps_its_router(run, fake, desired):
    pid = fake.add_peer("gw1")
    desired["limits"] = {"max_delete_percent": 100}
    net(desired)["routers"] = [{"peer": "gw1"}]
    run("apply", desired)
    fake.peers[pid]["name"] = "gw1-new"
    result = run("apply", desired)
    assert result.code == 0 and not result.changed and "gw1" in result.comment
    assert len(fake.routers) == 1


def test_req_p_34_existing_policy_with_two_rules(run, applied, desired):
    rules = applied.by_name("policies", "access")["rules"]
    rules.append(dict(rules[0], id="second", name="second"))
    result = run("apply", desired)
    assert result.code == 1 and "access" in result.comment and applied.writes() == []


def test_req_p_34_adopt_without_rules(run, fake, desired):
    everyone = fake.by_name("groups", "All")["id"]
    fake.add_policy("Default", [{"sources": [everyone], "destinations": [everyone],
                                 "bidirectional": True}], description="This is a default rule")
    before = copy.deepcopy(fake.by_name("policies", "Default")["rules"])
    desired["policies"]["Default"] = {"adopt": True, "enabled": False}
    assert run("apply", desired).code == 0
    after = fake.by_name("policies", "Default")
    assert after["enabled"] is False and after["rules"] == before
    assert run("apply", desired).changed is False
    desired["policies"]["Missing"] = {"adopt": True, "enabled": False}
    result = run("apply", desired)
    assert result.code == 1 and "Missing" in result.comment


def test_req_p_35_group_keeps_resources_and_peers(run, applied, desired):
    applied.by_name("groups", "users")["peers"] = [applied.add_peer("laptop")]
    resources = copy.deepcopy(applied.by_name("groups", "servers")["resources"])
    applied.add_peer("gw1")
    desired["groups"]["servers"] = {"peers": ["gw1"]}
    assert run("apply", desired).counts == (0, 1, 0)
    assert len(resources) == 3
    assert applied.by_name("groups", "servers")["resources"] == resources
    assert len(applied.by_name("groups", "users")["peers"]) == 1


def test_req_p_35_policy_keeps_checks_and_rule_id(run, applied, desired):
    policy = applied.by_name("policies", "access")
    policy["source_posture_checks"] = ["c1"]
    policy["rules"][0]["description"] = "by hand"
    rule_id = policy["rules"][0]["id"]
    rule(desired)["bidirectional"] = True
    run("apply", desired)
    policy = applied.by_name("policies", "access")
    assert policy["source_posture_checks"] == ["c1"]
    assert policy["rules"][0]["id"] == rule_id
    assert policy["rules"][0]["description"] == "by hand"


def test_req_p_35_rule_with_a_resource_as_destination(run, applied, desired):
    stored = applied.by_name("policies", "access")["rules"][0]
    stored["destinations"] = []
    stored["destinationResource"] = {"id": "r1", "type": "host"}
    assert run("apply", desired).counts == (0, 1, 0)
    assert "destinationResource" not in applied.by_name("policies", "access")["rules"][0]
    assert run("apply", desired).changed is False


def test_req_p_35_settings_keep_the_rest(run, applied, desired):
    applied.settings["extra"]["peer_approval_enabled"] = True
    before = copy.deepcopy(applied.settings)
    desired["settings"] = {"peer_login_expiration": 7200, "extra": {"user_approval_required": True}}
    assert run("apply", desired).counts == (0, 1, 0)
    before["peer_login_expiration"] = 7200
    before["extra"]["user_approval_required"] = True
    assert applied.settings == before
    body = applied.writes()[0][2]
    assert "onboarding" not in body and "embedded_idp_enabled" not in body["settings"]


def test_pure_functions_do_not_need_http(desired):
    """DESIGN 2.1: validate, normalise_actual, diff, check_guards work on plain data."""
    raw = {"groups": [{"id": "g0", "name": "All", "issued": "api", "peers": None,
                       "resources": None}],
           "peers": [], "networks": [], "resources": {}, "routers": {}, "policies": [],
           "account": {"id": "a", "settings": {}}}
    wanted, errors = na.validate(desired)
    assert errors == []
    plan = na.diff(wanted, na.normalise_actual(raw, MARK))
    assert len(plan.actions) == 9
    assert na.check_guards(plan, wanted["limits"]) == []
