"""netbird.user_sync: states, environment file, units."""
import json
import subprocess

import pytest

import render

KEYS = ("NETBIRD_URL", "NETBIRD_TOKEN", "AUTHENTIK_URL", "AUTHENTIK_TOKEN", "ALLOWED_GROUPS",
        "MAX_BLOCK")


@pytest.fixture
def pillar():
    data = render.pillar_example()
    data["netbird"]["user_sync"].update(netbird_token="nb-secret", authentik_token="ak-secret")
    return data


def states(pillar):
    return render.sls("user_sync", pillar)


def environment(pillar, tmp_path):
    """The file as systemd reads it; sh treats the quoting in the same way."""
    path = tmp_path / "env"
    path.write_text(render.managed_file("netbird-user-sync.env.jinja", pillar), encoding="utf-8")
    script = ". '%s'; printf '%%s\\0' %s" % (path, " ".join('"$%s"' % k for k in KEYS))
    out = subprocess.run(["sh", "-c", script], stdout=subprocess.PIPE, check=True, env={})
    return dict(zip(KEYS, out.stdout.decode("utf-8").split("\0")))


def test_states(pillar):
    found = states(pillar)
    assert [(k, v[0]) for k, v in found.items()] == [
        ("netbird_user_sync_dir", "file.directory"),
        ("netbird_user_sync_script", "file.managed"),
        ("netbird_user_sync_env", "file.managed"),
        ("netbird_user_sync_service", "file.managed"),
        ("netbird_user_sync_timer", "file.managed"),
        ("netbird_user_sync_reload", "cmd.run"),
        ("netbird_user_sync_running", "service.running")]
    assert found["netbird_user_sync_reload"][1]["onchanges"] == [
        {"file": "netbird_user_sync_service"}, {"file": "netbird_user_sync_timer"}]


def test_req_u_8_files_with_tokens(pillar, tmp_path):
    text = render.sls_text("user_sync", pillar)
    assert "nb-secret" not in text and "ak-secret" not in text
    env = states(pillar)["netbird_user_sync_env"][1]
    assert (env["mode"], env["user"], env["group"]) == ("0600", "root", "root")
    assert env["show_changes"] is False
    values = environment(pillar, tmp_path)
    assert (values["NETBIRD_TOKEN"], values["AUTHENTIK_TOKEN"]) == ("nb-secret", "ak-secret")
    assert json.loads(values["ALLOWED_GROUPS"]) == pillar["netbird"]["user_sync"]["allowed_groups"]
    assert values["MAX_BLOCK"] == "3"


def test_req_u_8_strange_values_survive(pillar, tmp_path):
    groups = ["it's, \"q\"", "$HOME `id` \\ 100% #x; é", "a\\nb"]
    pillar["netbird"]["user_sync"].update(allowed_groups=groups, netbird_token='a"$b`\\c')
    values = environment(pillar, tmp_path)
    assert json.loads(values["ALLOWED_GROUPS"]) == groups
    assert values["NETBIRD_TOKEN"] == 'a"$b`\\c'


def test_req_u_9_units(pillar):
    pillar["netbird"]["server"]["dir"] = "/srv/50% net"
    pillar["netbird"]["user_sync"]["interval"] = "5min"
    service = render.managed_file("netbird-user-sync.service.jinja", pillar).splitlines()
    assert "Type=oneshot" in service
    assert 'EnvironmentFile=/srv/50%% net/user_sync/env' in service
    assert ('ExecStart=/usr/bin/python3 "/srv/50%% net/user_sync/netbird_user_sync.py" --apply'
            in service)
    timer = render.managed_file("netbird-user-sync.timer.jinja", pillar).splitlines()
    assert "OnUnitActiveSec=5min" in timer and "WantedBy=timers.target" in timer


def test_req_u_9_timer_runs_and_restarts_on_change(pillar):
    running = states(pillar)["netbird_user_sync_running"][1]
    assert running["name"] == "netbird-user-sync.timer" and running["enable"] is True
    assert running["watch"] == [{"file": "netbird_user_sync_timer"}]


def test_req_u_10_nothing_starts_the_service_itself(pillar):
    """Only native states and daemon-reload after a change: test=true starts nothing."""
    commands = [v[1]["name"] for v in states(pillar).values() if v[0].startswith("cmd.")]
    assert commands == ["systemctl daemon-reload"]
    services = [v[1]["name"] for v in states(pillar).values() if v[0].startswith("service.")]
    assert services == ["netbird-user-sync.timer"]


def test_req_u_12_disabled(pillar):
    pillar["netbird"]["user_sync"]["enabled"] = False
    found = states(pillar)
    assert list(found) == ["netbird_user_sync_stopped"]
    function, arguments = found["netbird_user_sync_stopped"]
    assert function == "service.dead"
    assert arguments == {"name": "netbird-user-sync.timer", "enable": False}


def test_defaults(pillar, tmp_path):
    for key in ("enabled", "max_block", "interval"):
        del pillar["netbird"]["user_sync"][key]
    assert "netbird_user_sync_running" in states(pillar)
    assert environment(pillar, tmp_path)["MAX_BLOCK"] == "3"
    assert "OnUnitActiveSec=1min" in render.managed_file("netbird-user-sync.timer.jinja", pillar)


def test_max_block_zero_is_kept(pillar, tmp_path):
    pillar["netbird"]["user_sync"]["max_block"] = 0
    assert environment(pillar, tmp_path)["MAX_BLOCK"] == "0"


@pytest.mark.parametrize("key", ["netbird_url", "netbird_token", "authentik_url",
                                 "authentik_token", "allowed_groups"])
def test_req_u_13_missing_key(pillar, key):
    del pillar["netbird"]["user_sync"][key]
    with pytest.raises(render.RaisedInTemplate, match="netbird:user_sync:" + key):
        states(pillar)
