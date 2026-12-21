"""Exit nodes of the panel: REQ-P-50, 52, 55, 56, 57."""
import copy

import pytest

import netbird_apply as na

MARK = "Managed by Salt"
WARNING = "WARNING: exit node 'exit'"


@pytest.fixture
def desired(desired):
    desired["exit_nodes"] = {"exit": {"peer": "far", "groups": ["users"]}}
    return desired


@pytest.fixture
def far(fake):
    fake.add_peer("far")
    return fake


def exit_node(desired):
    return desired["exit_nodes"]["exit"]


def errors(desired):
    return na.validate(desired)[1]


def route(fake, name="exit"):
    return next((r for r in fake.routes.values() if r["network_id"] == name), None)


def test_req_p_50_defaults(desired):
    out, found = na.validate(desired)
    assert found == []
    assert out["exit_nodes"]["exit"] == {
        "peer": "far", "groups": ["users"], "enabled": True, "description": "", "adopt": False,
        "shared_with_networks": False}


@pytest.mark.parametrize("change, words", [
    ({"peer": 5}, "name must have"), ({"groups": []}, "groups must not be empty"),
    ({"groups": ["nobody"]}, "nobody"), ({"skip_auto_apply": False}, "unknown key"),
    ({"shared_with_networks": "yes"}, "must be of type bool")])
def test_req_p_50_rejects(desired, change, words):
    exit_node(desired).update(change)
    assert any("exit node 'exit'" in e and words in e for e in errors(desired)), errors(desired)


@pytest.mark.parametrize("key", ["peer", "groups"])
def test_req_p_50_rejects_missing_key(desired, key):
    del exit_node(desired)[key]
    assert any("%r is missing" % key in e for e in errors(desired))


def test_req_p_50_name_has_at_most_40_characters(desired):
    desired["exit_nodes"] = {"x" * 41: exit_node(desired)}
    assert any("40 characters" in e for e in errors(desired))


def test_req_p_50_creates(run, far, desired):
    result = run("apply", desired)
    assert result.code == 0 and "WARNING" not in result.comment, result.comment
    found = route(far)
    assert found["network"] == "0.0.0.0/0" and found["skip_auto_apply"] is True
    assert found["masquerade"] is True and found["enabled"] is True
    assert found["peer"] == far.by_name("peers", "far")["id"]
    assert found["groups"] == [far.by_name("groups", "users")["id"]]
    assert found["description"] == MARK
    assert run("apply", desired).changed is False


@pytest.mark.parametrize("change", [{"description": "x"}, {"groups": ["servers"]}, {"peer": "far2"},
                                    {"enabled": False}])
def test_req_p_50_each_field_gives_one_update(run, far, desired, change):
    far.add_peer("far2")
    run("apply", desired)
    exit_node(desired).update(change)
    assert run("apply", desired).counts == (0, 1, 0)
    assert run("apply", desired).changed is False


@pytest.mark.parametrize("key", ["skip_auto_apply", "masquerade"])
def test_req_p_50_nobody_is_switched_without_asking(run, far, desired, key):
    run("apply", desired)
    route(far)[key] = False
    assert run("apply", desired).counts == (0, 1, 0)
    assert route(far)[key] is True


def test_req_p_35_exit_node_keeps_foreign_fields(run, far, desired):
    run("apply", desired)
    foreign = {"metric": 100, "keep_route": True,
               "access_control_groups": [far.by_name("groups", "gw")["id"]]}
    route(far).update(foreign)
    assert run("apply", desired).changed is False
    exit_node(desired)["description"] = "x"
    assert run("apply", desired).counts == (0, 1, 0)
    assert {k: route(far)[k] for k in foreign} == foreign


def test_req_p_50_unregistered_peer(run, far, desired):
    run("apply", desired)
    before = copy.deepcopy(route(far))
    far.by_name("peers", "far")["name"] = "renamed"
    result = run("apply", desired)
    assert result.code == 0 and result.changed is False and route(far) == before
    assert "exit node 'exit': peer 'far' is not registered, skipped" in result.comment


@pytest.mark.parametrize("change", ["disable", "absent"])
def test_req_p_52_warning(run, far, desired, change):
    run("apply", desired)
    if change == "disable":
        exit_node(desired)["enabled"] = False
    else:
        del desired["exit_nodes"]
        desired["absent"] = {"exit_nodes": ["exit"]}
    for mode in ("plan", "apply"):
        assert run(mode, desired).comment.startswith(WARNING)
    assert WARNING not in run("apply", desired).comment
    assert (route(far) is None) == (change == "absent")


@pytest.mark.parametrize("how", ["peer", "group"])
def test_req_p_55_gateway_of_a_network(run, far, desired, how):
    if how == "peer":
        desired["networks"]["net"]["routers"] = [{"peer": "far"}]
    else:
        far.add_group("gw", peers=[far.by_name("peers", "far")["id"]])
    result = run("apply", desired)
    assert result.code == 1 and "shared_with_networks: true" in result.comment
    assert "'net'" in result.comment and far.writes() == []
    exit_node(desired)["shared_with_networks"] = True
    assert run("apply", desired).code == 0 and route(far)


def test_req_p_55_group_filled_by_the_same_run(run, far, desired):
    desired["groups"]["gw"] = {"peers": ["far"]}
    assert "shared_with_networks" in run("apply", desired).comment


@pytest.mark.parametrize("whole", [True, False])
def test_req_p_56_not_in_pillar_is_an_error(run, far, desired, whole):
    run("apply", desired)
    far.requests.clear()
    if whole:
        del desired["exit_nodes"]
    else:
        desired["exit_nodes"] = {}
    result = run("apply", desired)
    assert result.code == 1 and "absent" in result.comment and far.writes() == []
    assert route(far)


def test_req_p_15_other_routes_and_unmanaged_exit_nodes(run, far, desired):
    gid, pid = far.add_group("staff"), far.by_name("peers", "far")["id"]
    far.add_route("lan", pid, [gid], "192.0.2.0/24", MARK)
    far.add_route("exit", pid, [gid], "198.51.100.0/24", MARK)
    far.add_route("by-hand", pid, [gid])
    before = copy.deepcopy(far.routes)
    assert run("apply", desired).code == 0
    assert {k: far.routes[k] for k in before} == before and len(far.routes) == 4


def test_req_p_12_exit_node_needs_adopt(run, far, desired):
    far.add_route("exit", far.by_name("peers", "far")["id"], [far.add_group("staff")])
    result = run("apply", desired)
    assert result.code == 1 and "adopt: true" in result.comment
    exit_node(desired)["adopt"] = True
    assert run("apply", desired).code == 0 and route(far)["description"] == MARK


def test_req_p_26_exit_node_order(run, far, desired):
    run("apply", desired)
    kinds = [p.split("/")[2] for _, p, _ in far.writes()]
    assert kinds.index("routes") > kinds.index("policies")
    far.requests.clear()
    del desired["exit_nodes"], desired["groups"]["users"]
    desired["policies"] = {}
    desired["absent"] = {"exit_nodes": ["exit"], "groups": ["users"]}
    assert run("apply", desired).code == 0
    assert [p.split("/")[2] for m, p, _ in far.writes()] == ["routes", "policies", "groups"]


def test_req_p_57_endpoint_is_gone(run, far, desired):
    far.fail("GET", "/api/routes", status=404, body="404 page not found", ctype="text/plain")
    result = run("apply", desired)
    assert result.code == 1 and "GET /routes: status 404" in result.comment and far.writes() == []
    far.fail("GET", "/api/routes", status=200, body='{"routes": []}')
    result = run("apply", desired)
    assert result.code == 1 and "GET /routes" in result.comment and far.writes() == []
