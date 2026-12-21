"""netbird.gateway: rendering."""
import json
import subprocess

import pytest

import render

KEY = "SETUP-KEY-FROM-PILLAR"


@pytest.fixture
def pillar():
    data = render.pillar_example()
    data["netbird"]["gateway"]["setup_key"] = KEY
    return data


def states(pillar):
    return render.sls("gateway", pillar)


def test_states(pillar):
    assert [(k, v[0]) for k, v in states(pillar).items()] == [
        ("netbird_gateway_apt_key", "file.managed"), ("netbird_gateway_apt_source", "file.managed"),
        ("netbird_gateway_package", "pkg.installed"), ("netbird_gateway_service", "service.running"),
        ("netbird_gateway_ipv4_forwarding", "sysctl.present"),
        ("netbird_gateway_script", "file.managed"), ("netbird_gateway_setup_key", "file.managed"),
        ("netbird_gateway_client", "cmd.run")]


def test_req_w_1_repository_and_package(pillar):
    found = states(pillar)
    key, source = found["netbird_gateway_apt_key"][1], found["netbird_gateway_apt_source"][1]
    assert key["name"] == "/usr/share/keyrings/netbird-archive-keyring.gpg"
    assert (render.ROOT / key["source"].replace("salt://", "")).stat().st_size > 1000
    # Exactly the line of the installation guide, so that an existing host shows no change.
    assert source["name"] == "/etc/apt/sources.list.d/netbird.list"
    assert source["contents"] == ("deb [signed-by=/usr/share/keyrings/netbird-archive-keyring.gpg] "
                                  "https://pkgs.netbird.io/debian stable main")
    package = found["netbird_gateway_package"][1]
    assert (package["name"], package["version"]) == ("netbird", "0.85.1")
    assert package["hold"] is True and package["update_holds"] is True


def test_req_w_2_setup_key(pillar):
    text = render.sls_text("gateway", pillar)
    assert KEY not in text
    key = states(pillar)["netbird_gateway_setup_key"][1]
    assert key["contents_pillar"] == "netbird:gateway:setup_key" and key["mode"] == "0600"
    assert key["show_changes"] is False
    assert " registered --management-url " in key["unless"]


def test_req_w_2_nothing_can_fail_between_the_key_and_the_script(pillar):
    """Otherwise the key would stay on the host: only the script deletes it."""
    pillar["netbird"]["gateway"]["ipv6_forwarding"] = True
    found = states(pillar)
    names = list(found)
    assert names[-2:] == ["netbird_gateway_setup_key", "netbird_gateway_client"]
    needed = {list(r.values())[0] for r in found["netbird_gateway_setup_key"][1]["require"]}
    assert needed == {"netbird_gateway_service", "netbird_gateway_script",
                      "netbird_gateway_ipv4_forwarding", "netbird_gateway_ipv6_forwarding"}
    assert found["netbird_gateway_client"][1]["require"] == [{"file": "netbird_gateway_setup_key"}]


def test_req_w_3_options(pillar):
    run = states(pillar)["netbird_gateway_client"][1]
    assert run["name"].startswith("python3 /usr/local/lib/netbird-formula/netbird_gateway.py apply "
                                  "--management-url https://netbird.example.org --wireguard-port 51820 ")
    assert " --disable-dns" in run["name"] and " --disable-client-routes" in run["name"]
    pillar["netbird"]["gateway"].update(disable_dns=False, disable_client_routes=False)
    assert "--disable" not in states(pillar)["netbird_gateway_client"][1]["name"]


def test_defaults(pillar):
    before = states(pillar)
    for key in ("wireguard_port", "disable_dns", "disable_client_routes", "ipv6_forwarding"):
        del pillar["netbird"]["gateway"][key]
    assert states(pillar) == before


def test_req_w_4_forwarding(pillar):
    assert states(pillar)["netbird_gateway_ipv4_forwarding"][1] == {
        "name": "net.ipv4.ip_forward", "value": 1}
    pillar["netbird"]["gateway"]["ipv6_forwarding"] = True
    assert states(pillar)["netbird_gateway_ipv6_forwarding"][1] == {
        "name": "net.ipv6.conf.all.forwarding", "value": 1}


def test_req_w_5_no_dangerous_command(pillar):
    text = render.sls_text("gateway", pillar)
    for word in ("netbird down", "deregister", "/var/lib/netbird", "absent", "purge", "removed"):
        assert word not in text


def test_req_w_6_first_test_run(pillar):
    test_name = states(pillar)["netbird_gateway_client"][1]["stateful"][0]["test_name"]
    out = subprocess.run(["sh", "-c", test_name.replace("/usr/local/lib", "/nonexistent")],
                         stdout=subprocess.PIPE, check=True).stdout
    answer = json.loads(out.decode())
    assert answer["changed"] is True and "will be installed" in answer["comment"]
    assert " plan --management-url " in test_name


def test_req_w_7_service(pillar):
    assert states(pillar)["netbird_gateway_service"][1]["name"] == "netbird"
    assert states(pillar)["netbird_gateway_service"][1]["enable"] is True


@pytest.mark.parametrize("key", ["management_url", "version", "setup_key"])
def test_missing_key(pillar, key):
    del pillar["netbird"]["gateway"][key]
    with pytest.raises(render.RaisedInTemplate, match="netbird:gateway:" + key):
        states(pillar)


def test_req_w_1_version_is_fixed(pillar):
    pillar["netbird"]["gateway"]["version"] = "latest"
    with pytest.raises(render.RaisedInTemplate, match="netbird:gateway:version"):
        states(pillar)


def test_req_w_10_resolver_address_is_optional(pillar):
    pillar["netbird"]["gateway"]["dns_resolver_address"] = "127.0.0.153:5053"
    assert "--dns-resolver-address 127.0.0.153:5053" in render.sls(
        "gateway", pillar)["netbird_gateway_client"][1]["name"]
    del pillar["netbird"]["gateway"]["dns_resolver_address"]
    assert "resolver" not in render.sls_text("gateway", pillar)
