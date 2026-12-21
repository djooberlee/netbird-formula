"""netbird.user_sync_authentik: states, environment file, units."""
import json
import subprocess

import pytest

import render

KEYS = ("NETBIRD_URL", "NETBIRD_TOKEN", "AUTHENTIK_URL", "AUTHENTIK_TOKEN", "ALLOWED_GROUPS",
        "MAX_BLOCK")


OLD = [("netbird_user_sync_authentik_old_timer", "service.dead"),
       ("netbird_user_sync_authentik_old_files", "file.absent"),
       ("netbird_user_sync_authentik_old_dir", "cmd.run"),
       ("netbird_user_sync_authentik_old_dir_kept", "test.show_notification"),
       ("netbird_user_sync_authentik_old_reload", "cmd.run")]


@pytest.fixture
def pillar():
    data = render.pillar_example()
    data["netbird"]["user_sync_authentik"].update(netbird_token="nb-secret", authentik_token="ak-secret")
    return data


def states(pillar):
    return render.sls("user_sync_authentik", pillar)


def environment(pillar, tmp_path):
    """The file as systemd reads it; sh treats the quoting in the same way."""
    path = tmp_path / "env"
    path.write_text(render.managed_file("netbird-user-sync-authentik.env.jinja", pillar), encoding="utf-8")
    script = ". '%s'; printf '%%s\\0' %s" % (path, " ".join('"$%s"' % k for k in KEYS))
    out = subprocess.run(["sh", "-c", script], stdout=subprocess.PIPE, check=True, env={})
    return dict(zip(KEYS, out.stdout.decode("utf-8").split("\0")))


def test_states(pillar):
    found = states(pillar)
    assert [(k, v[0]) for k, v in found.items()] == [
        ("netbird_user_sync_authentik_dir", "file.directory"),
        ("netbird_user_sync_authentik_script", "file.managed"),
        ("netbird_user_sync_authentik_env", "file.managed"),
        ("netbird_user_sync_authentik_service", "file.managed"),
        ("netbird_user_sync_authentik_timer", "file.managed"),
        ("netbird_user_sync_authentik_reload", "cmd.run"),
        ("netbird_user_sync_authentik_running", "service.running")] + OLD
    assert found["netbird_user_sync_authentik_reload"][1]["onchanges"] == [
        {"file": "netbird_user_sync_authentik_service"}, {"file": "netbird_user_sync_authentik_timer"}]


def test_req_u_8_files_with_tokens(pillar, tmp_path):
    text = render.sls_text("user_sync_authentik", pillar)
    assert "nb-secret" not in text and "ak-secret" not in text
    env = states(pillar)["netbird_user_sync_authentik_env"][1]
    assert (env["mode"], env["user"], env["group"]) == ("0600", "root", "root")
    assert env["show_changes"] is False
    values = environment(pillar, tmp_path)
    assert (values["NETBIRD_TOKEN"], values["AUTHENTIK_TOKEN"]) == ("nb-secret", "ak-secret")
    assert json.loads(values["ALLOWED_GROUPS"]) == pillar["netbird"]["user_sync_authentik"]["allowed_groups"]
    assert values["MAX_BLOCK"] == "3"


def test_req_u_8_strange_values_survive(pillar, tmp_path):
    groups = ["it's, \"q\"", "$HOME `id` \\ 100% #x; é", "a\\nb"]
    pillar["netbird"]["user_sync_authentik"].update(allowed_groups=groups, netbird_token='a"$b`\\c')
    values = environment(pillar, tmp_path)
    assert json.loads(values["ALLOWED_GROUPS"]) == groups
    assert values["NETBIRD_TOKEN"] == 'a"$b`\\c'


def test_req_u_9_units(pillar):
    pillar["netbird"]["server"]["dir"] = "/srv/50% net"
    pillar["netbird"]["user_sync_authentik"]["interval"] = "5min"
    service = render.managed_file("netbird-user-sync-authentik.service.jinja", pillar).splitlines()
    assert "Type=oneshot" in service
    assert 'EnvironmentFile=/srv/50%% net/user_sync_authentik/env' in service
    assert ('ExecStart=/usr/bin/python3 "/srv/50%% net/user_sync_authentik/netbird_user_sync_authentik.py" --apply'
            in service)
    timer = render.managed_file("netbird-user-sync-authentik.timer.jinja", pillar).splitlines()
    assert "OnUnitActiveSec=5min" in timer and "WantedBy=timers.target" in timer


def test_req_u_9_timer_runs_and_restarts_on_change(pillar):
    running = states(pillar)["netbird_user_sync_authentik_running"][1]
    assert running["name"] == "netbird-user-sync-authentik.timer" and running["enable"] is True
    assert running["watch"] == [{"file": "netbird_user_sync_authentik_timer"}]


def test_req_u_10_nothing_starts_the_service_itself(pillar):
    """Only native states, daemon-reload after a change and rmdir: test=true starts nothing."""
    commands = [v[1]["name"] for v in states(pillar).values() if v[0].startswith("cmd.")]
    assert commands == ["systemctl daemon-reload", "rmdir /root/netbird/user_sync",
                        "systemctl daemon-reload"]
    services = [v[1]["name"] for v in states(pillar).values() if v[0] == "service.running"]
    assert services == ["netbird-user-sync-authentik.timer"]


def test_req_u_12_disabled(pillar):
    pillar["netbird"]["user_sync_authentik"]["enabled"] = False
    found = states(pillar)
    assert list(found) == ["netbird_user_sync_authentik_stopped"] + [k for k, _ in OLD]
    function, arguments = found["netbird_user_sync_authentik_stopped"]
    assert function == "service.dead"
    assert arguments == {"name": "netbird-user-sync-authentik.timer", "enable": False}


@pytest.mark.parametrize("enabled", [True, False])
def test_req_u_15_the_state_removes_what_the_old_one_left(pillar, enabled):
    pillar["netbird"]["user_sync_authentik"]["enabled"] = enabled
    found = states(pillar)
    assert [(k, found[k][0]) for k, _ in OLD] == OLD
    timer, files, rmdir, kept, reload = (found[k][1] for k, _ in OLD)
    assert timer["name"] == "netbird-user-sync.timer" and timer["enable"] is False
    # Only named files, never the directory as a whole.
    assert files["names"] == ["/etc/systemd/system/netbird-user-sync.timer",
                              "/etc/systemd/system/netbird-user-sync.service",
                              "/root/netbird/user_sync/env",
                              "/root/netbird/user_sync/netbird_user_sync.py"]
    assert files["require"] == [{"service": OLD[0][0]}]
    assert rmdir["name"] == "rmdir /root/netbird/user_sync"
    assert rmdir["require"] == [{"file": OLD[1][0]}]
    assert kept["require"] == [{"cmd": OLD[2][0]}]
    assert "/root/netbird/user_sync" in kept["text"]
    assert reload["onchanges"] == [{"file": OLD[1][0]}]
    # The new timer runs first: if it fails, the old one goes on.
    new = "running" if enabled else "stopped"
    assert timer["require"] == [{"service": "netbird_user_sync_authentik_" + new}]


def test_req_u_14_no_other_state_needs_authentik(pillar):
    del pillar["netbird"]["user_sync_authentik"]
    for state in ("server", "panel", "gateway"):
        text = render.sls_text(state, pillar)
        assert "netbird_user_sync" not in text
    for name in ("docker-compose.yml.jinja", "config.yaml.jinja", "dashboard.env.jinja"):
        assert "authentik" not in render.managed_file(name, pillar).lower()


def test_defaults(pillar, tmp_path):
    for key in ("enabled", "max_block", "interval"):
        del pillar["netbird"]["user_sync_authentik"][key]
    assert "netbird_user_sync_authentik_running" in states(pillar)
    assert environment(pillar, tmp_path)["MAX_BLOCK"] == "3"
    assert "OnUnitActiveSec=1min" in render.managed_file("netbird-user-sync-authentik.timer.jinja", pillar)


def test_max_block_zero_is_kept(pillar, tmp_path):
    pillar["netbird"]["user_sync_authentik"]["max_block"] = 0
    assert environment(pillar, tmp_path)["MAX_BLOCK"] == "0"


@pytest.mark.parametrize("key", ["netbird_url", "netbird_token", "authentik_url",
                                 "authentik_token", "allowed_groups"])
def test_req_u_13_missing_key(pillar, key):
    del pillar["netbird"]["user_sync_authentik"][key]
    with pytest.raises(render.RaisedInTemplate, match="netbird:user_sync_authentik:" + key):
        states(pillar)
