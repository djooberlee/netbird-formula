"""netbird.panel, the macro for pillars and pillar.example."""
import copy
import json
import subprocess

import pytest

import netbird_apply
import render

TOKEN = "nbp_secretFromPillar"


@pytest.fixture
def pillar():
    data = render.pillar_example()
    data["netbird"]["panel"]["token"] = TOKEN
    return data


def states(pillar):
    return render.sls("panel", pillar)


def test_states_and_their_order(pillar):
    assert list(states(pillar)) == ["netbird_panel_dir", "netbird_panel_token",
                                    "netbird_panel_script", "netbird_panel_desired",
                                    "netbird_panel_apply"]
    required = states(pillar)["netbird_panel_apply"][1]["require"]
    assert [list(r.values())[0] for r in required] == [
        "netbird_panel_token", "netbird_panel_script", "netbird_panel_desired"]


def test_req_g_4_modes(pillar):
    found = states(pillar)
    for state_id, mode in (("netbird_panel_dir", "0700"), ("netbird_panel_token", "0600"),
                           ("netbird_panel_script", "0700"), ("netbird_panel_desired", "0600")):
        arguments = found[state_id][1]
        assert (arguments["mode"], arguments["user"], arguments["group"]) == (mode, "root", "root")


def test_req_g_4_token_is_not_in_the_rendered_state(pillar):
    assert TOKEN not in render.sls_text("panel", pillar)
    token = states(pillar)["netbird_panel_token"][1]
    assert token["contents_pillar"] == "netbird:panel:token" and token["show_changes"] is False


def test_desired_json_content(pillar):
    desired = json.loads(states(pillar)["netbird_panel_desired"][1]["contents"])
    panel = pillar["netbird"]["panel"]
    assert desired.pop("schema_version") == 1
    assert desired == {k: v for k, v in panel.items() if k not in ("token", "url")}


def test_req_p_4_both_commands_get_the_same_desired_state(pillar):
    found = states(pillar)
    run = found["netbird_panel_apply"][1]
    assert run["stdin"] == found["netbird_panel_desired"][1]["contents"]
    assert " apply --desired - " in run["name"]
    assert " plan --desired - " in run["stateful"][0]["test_name"]


def test_req_p_42_rendering_is_stable(pillar):
    def turned(value):
        if isinstance(value, dict):
            return {k: turned(v) for k, v in reversed(list(value.items()))}
        return value

    assert render.sls_text("panel", pillar) == render.sls_text("panel", copy.deepcopy(pillar))
    assert (states(pillar)["netbird_panel_desired"] == states(turned(pillar))["netbird_panel_desired"])


@pytest.mark.parametrize("path", ["server:dir", "panel:url", "panel:token", "panel", "server"])
@pytest.mark.parametrize("empty", [False, True])
def test_req_p_8_missing_key(pillar, path, empty):
    *parents, last = path.split(":")
    where = pillar["netbird"]
    for part in parents:
        where = where[part]
    if empty:
        where[last] = None
    else:
        del where[last]
    with pytest.raises(render.RaisedInTemplate, match="netbird:" + path):
        states(pillar)


def test_text_survives_yaml_and_json(pillar):
    text = "Ünï: \"q\" 'a' #{{ x }} \\ \t\n- b"
    pillar["netbird"]["panel"]["networks"]["servers"]["description"] = text
    desired = json.loads(states(pillar)["netbird_panel_desired"][1]["contents"])
    assert desired["networks"]["servers"]["description"] == text


def shell(command, stdin):
    return subprocess.run(["sh", "-c", command], input=stdin, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True, timeout=60)


def test_req_p_7_first_test_run(pillar, tmp_path):
    """The script is not on the host yet. The quoting must survive a strange directory."""
    pillar["netbird"]["server"]["dir"] = str(tmp_path / "it's a dir")
    run = states(pillar)["netbird_panel_apply"][1]
    result = shell(run["stateful"][0]["test_name"], run["stdin"])
    assert result.returncode == 0
    answer = json.loads(result.stdout)
    assert answer["changed"] is True and "will be installed" in answer["comment"]


def test_req_p_7_commands_run_in_a_shell(pillar, tmp_path, fake):
    """The rendered commands themselves, against the fake: test, apply, test."""
    from fake_netbird import TOKEN as PANEL_TOKEN
    directory = tmp_path / "it's a dir" / "panel"
    directory.mkdir(parents=True)
    pillar["netbird"]["server"]["dir"] = str(directory.parent)
    pillar["netbird"]["panel"]["url"] = fake.url
    fake.add_policy("Default", [{}])
    run = states(pillar)["netbird_panel_apply"][1]
    (directory / "netbird_apply.py").write_text(
        (render.ROOT / "netbird/files/netbird_apply.py").read_text())
    assert "will be installed" in shell(run["stateful"][0]["test_name"], run["stdin"]).stdout
    (directory / "token").write_text(PANEL_TOKEN + "\n")

    plan = shell(run["stateful"][0]["test_name"], run["stdin"])
    assert plan.returncode == 0, plan.stdout
    assert json.loads(plan.stdout)["changed"] is True and fake.writes() == []
    done = shell(run["name"], run["stdin"])
    assert done.returncode == 0, done.stdout
    again = shell(run["stateful"][0]["test_name"], run["stdin"])
    assert json.loads(again.stdout)["changed"] is False

    refused = shell(run["stateful"][0]["test_name"], "{}")
    assert refused.returncode == 1


# --- the macro ---

def resources(servers, groups=("g",)):
    return json.loads(render.template(
        "{% from 'netbird/macros.jinja' import resources_from_map %}"
        "{{ resources_from_map(servers, groups) }}", servers=servers, groups=list(groups)))


def test_req_p_40_map_to_resources():
    assert resources({"b.example.org": "198.51.100.2", "a.example.org": "198.51.100.1"}) == [
        {"name": "a.example.org", "address": "198.51.100.1", "groups": ["g"]},
        {"name": "b.example.org", "address": "198.51.100.2", "groups": ["g"]}]
    assert resources({}) == []


def test_req_p_40_names_that_share_an_address():
    found = resources({"c": "198.51.100.1/32", "a": "198.51.100.1", "b": " 198.51.100.1 ",
                       "site": "*.example.org"})
    assert found == [
        {"name": "a", "address": "198.51.100.1", "groups": ["g"], "description": "Also: b, c"},
        {"name": "site", "address": "*.example.org", "groups": ["g"]}]


def test_req_p_40_order_of_the_map_does_not_matter():
    servers = {"b": "198.51.100.1", "B": "198.51.100.1", "a": "198.51.100.3", "A": "198.51.100.3"}
    assert resources(servers) == resources(dict(reversed(list(servers.items()))))


def test_req_p_41_macro_trims_names():
    assert resources({" a ": "198.51.100.1"})[0]["name"] == "a"


# --- pillar.example ---

def test_example_is_valid(pillar):
    desired = json.loads(states(pillar)["netbird_panel_desired"][1]["contents"])
    assert netbird_apply.validate(desired)[1] == []
    assert len(desired["networks"]["servers"]["resources"]) > 2


def test_example_shows_every_limit_with_its_default(pillar):
    assert pillar["netbird"]["panel"]["limits"] == netbird_apply.DEFAULT_LIMITS


def test_init_includes_nothing():
    assert render.sls("init", {}) == {}
