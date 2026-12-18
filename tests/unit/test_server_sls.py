"""netbird.server: the files of the installer are reproduced, secrets stay hidden."""
import difflib

import pytest
import yaml

import render

FIXTURES = render.ROOT / "tests/fixtures/panel"
SECRETS = yaml.safe_load((FIXTURES / "config.yaml").read_text())["server"]


@pytest.fixture
def pillar():
    data = render.pillar_example()
    data["netbird"]["server"]["secrets"] = {
        "auth_secret": SECRETS["authSecret"],
        "session_cookie_encryption_key": SECRETS["auth"]["sessionCookieEncryptionKey"],
        "store_encryption_key": SECRETS["store"]["encryptionKey"]}
    return data


def states(pillar):
    return render.sls("server", pillar)


@pytest.mark.parametrize("name", ["config.yaml", "dashboard.env"])
def test_req_g_8_files_equal_the_installer(pillar, name):
    assert render.managed_file(name + ".jinja", pillar) == (FIXTURES / name).read_text()


def test_req_g_8_compose_file_differs_only_where_allowed(pillar):
    old = (FIXTURES / "docker-compose.yml").read_text().splitlines()
    new = render.managed_file("docker-compose.yml.jinja", pillar).splitlines()
    changes = [x for x in difflib.ndiff(old, new) if x[0] in "+-"]
    assert changes == [
        "+ name: netbird", "+ ",
        "-     image: netbirdio/dashboard:latest", "+     image: netbirdio/dashboard:v2.102.1",
        "-     image: netbirdio/netbird-server:latest",
        "+     image: netbirdio/netbird-server:0.85.1"]


def test_req_g_3_values_come_from_pillar(pillar):
    pillar["netbird"]["server"].update(
        domain="vpn.example.net", letsencrypt_email="ops@example.net", stun_port=3479,
        docker_subnet="192.0.2.64/26", traefik_ip="192.0.2.70", log_level="debug",
        compose_project="vpn")
    compose = yaml.safe_load(render.managed_file("docker-compose.yml.jinja", pillar))
    config = yaml.safe_load(render.managed_file("config.yaml.jinja", pillar))["server"]
    env = render.managed_file("dashboard.env.jinja", pillar)
    for text in (str(compose), str(config), env):
        assert "netbird.example.org" not in text and "vpn.example.net" in text
        assert "172.30" not in text and "3478" not in text
    assert compose["name"] == "vpn"
    assert compose["services"]["netbird-server"]["ports"] == ["3479:3479/udp"]
    assert compose["networks"]["netbird"]["ipam"]["config"] == [
        {"subnet": "192.0.2.64/26", "gateway": "192.0.2.65"}]
    assert compose["services"]["traefik"]["networks"]["netbird"]["ipv4_address"] == "192.0.2.70"
    assert config["reverseProxy"] == {"trustedHTTPProxies": ["192.0.2.70/32"],
                                      "trustedPeers": ["192.0.2.70/32"]}
    assert config["stunPorts"] == [3479] and config["logLevel"] == "debug"


def test_defaults(pillar):
    full = {n: render.managed_file(n + ".jinja", pillar)
            for n in ("docker-compose.yml", "config.yaml", "dashboard.env")}
    for key in ("compose_project", "stun_port", "docker_subnet", "traefik_ip", "log_level"):
        del pillar["netbird"]["server"][key]
    assert full == {n: render.managed_file(n + ".jinja", pillar) for n in full}


@pytest.mark.parametrize("image", ["server", "dashboard", "traefik"])
@pytest.mark.parametrize("value", ["example/x:latest", "example/x", "registry.example.org:5000/x",
                                   "example/x:", None])
def test_req_s_1_image_without_a_version(pillar, image, value):
    pillar["netbird"]["server"]["images"][image] = value
    with pytest.raises(render.RaisedInTemplate, match="netbird:server:images:" + image):
        states(pillar)


@pytest.mark.parametrize("value", ["registry.example.org:5000/x:1.2", "x@sha256:" + "0" * 64])
def test_req_s_1_other_fixed_images(pillar, value):
    pillar["netbird"]["server"]["images"]["server"] = value
    assert states(pillar)


def test_req_s_2_project_name_does_not_depend_on_the_directory(pillar):
    pillar["netbird"]["server"]["dir"] = "/srv/elsewhere"
    assert render.managed_file("docker-compose.yml.jinja", pillar).startswith("name: netbird\n")


def test_req_s_3_when_compose_runs(pillar):
    found = states(pillar)
    up, recreate, running = (found["netbird_server_" + n][1] for n in ("up", "config", "running"))
    assert up["name"] == "docker compose up -d"
    assert up["onchanges"] == [{"file": "netbird_server_compose"}, {"file": "netbird_server_dashboard"}]
    assert recreate["name"] == "docker compose up -d --force-recreate --no-deps netbird-server"
    assert recreate["onchanges"] == [{"file": "netbird_server_config_file"}]
    assert running["name"] == "docker compose up -d" and "unless" in running
    for command in (up, recreate, running):
        assert command["cwd"] == "/root/netbird"


def test_req_s_4_waits_only_after_a_start(pillar):
    function, wait = states(pillar)["netbird_server_answers"]
    assert function == "http.wait_for_successful_query"
    assert wait["name"] == "https://netbird.example.org/api/instance" and wait["status"] == 200
    assert wait["onchanges"] == [{"cmd": "netbird_server_up"}, {"cmd": "netbird_server_config"},
                                 {"cmd": "netbird_server_running"}]


@pytest.mark.parametrize("key", ["auth_secret", "session_cookie_encryption_key",
                                 "store_encryption_key"])
@pytest.mark.parametrize("value", [None, ""])
def test_req_s_5_missing_secret(pillar, key, value):
    pillar["netbird"]["server"]["secrets"][key] = value
    with pytest.raises(render.RaisedInTemplate, match="netbird:server:secrets:" + key):
        states(pillar)


@pytest.mark.parametrize("key", ["domain", "dir", "letsencrypt_email"])
def test_missing_key(pillar, key):
    del pillar["netbird"]["server"][key]
    with pytest.raises(render.RaisedInTemplate, match="netbird:server:" + key):
        states(pillar)


def test_req_s_5_and_g_4_secrets_are_hidden(pillar):
    text = render.sls_text("server", pillar)
    for secret in pillar["netbird"]["server"]["secrets"].values():
        assert secret not in text
    config = states(pillar)["netbird_server_config_file"][1]
    assert config["mode"] == "0600" and config["show_changes"] is False


def test_req_s_6_nothing_is_removed(pillar):
    text = render.sls_text("server", pillar)
    for word in ("down", "volume", "rm ", "absent", "prune", "renew-anon"):
        assert word not in text


def test_req_s_7_docker_is_checked_first(pillar):
    found = states(pillar)
    first = list(found)[0]
    function, arguments = found[first]
    assert function == "test.fail_without_changes" and arguments["failhard"] is True
    assert arguments["unless"] == "docker compose version"
    assert "docker compose" in arguments["name"]
