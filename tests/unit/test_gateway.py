"""netbird_gateway.py with a fake `netbird` command that behaves like client 0.85.1."""
import json
import os
import signal
import sys

import pytest

import netbird_gateway as gateway

KEY = "AAAAAAAA-1111-2222-3333-BBBBBBBBBBBB"
URL = "https://netbird.example.org"

# State is in state.json next to the command. Observed with the real client: on a connected
# client `up` ignores its flags and exits with 0; `down` keeps the identity.
FAKE = r'''#!%s
import json, os, pathlib, sys, time, urllib.parse
here = pathlib.Path(__file__).resolve().parent
state = json.loads((here / "state.json").read_text())
config = json.loads((here / "default.json").read_text())
args = sys.argv[1:]
with open(here / "calls", "a") as log: log.write(json.dumps(args) + "\n")
def save():
    (here / "state.json").write_text(json.dumps(state)); (here / "default.json").write_text(json.dumps(config))
def flag(name):
    for i, a in enumerate(args):
        if a == name: return args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else "true"
        if a.startswith(name + "="): return a.split("=", 1)[1]
if args[:1] == ["status"]:
    if state["status"] == "dead": sys.exit("failed to connect to daemon error: context deadline exceeded")
    if state.get("idle_after"):
        state["idle_after"] -= 1; state["status"] = "Connecting" if state["idle_after"] else "Idle"; save()
    if state.get("ready_after"):
        state["ready_after"] -= 1; save(); print(json.dumps({"daemonStatus": "Connecting", "profileName": "default"})); sys.exit()
    print(json.dumps({"daemonStatus": state["status"], "profileName": state.get("profile", "default")})); sys.exit()
if args[:1] == ["down"]:
    if state.get("down_fails"): sys.exit("down failed")
    if state.get("slow_down"): state["status"] = "Connecting"; state["idle_after"] = 3; save(); sys.exit("Error: DeadlineExceeded")
    state["status"] = "Idle"; save(); print("Disconnected"); sys.exit()
assert args[0] == "up", args
if state["status"] == "Connected": print("Already connected"); sys.exit()
if state.get("up_hangs"): time.sleep(30)
if state.get("up_fails"):
    state["up_fails"] -= 1; save(); sys.exit("Error: login failed with " + (open(flag("--setup-key-file")).read() if flag("--setup-key-file") else ""))
if state["status"] != "Idle" or not state.get("registered", True):
    path = flag("--setup-key-file")
    if not path or open(path).read().strip() != "%s": sys.exit("Error: setup key is invalid")
if not state.get("up_lies"):
    url = flag("--management-url")
    if url:
        u = urllib.parse.urlsplit(url); config["ManagementURL"] = {"Scheme": u.scheme, "Host": u.netloc if ":" in u.netloc else u.netloc + ":443"}
    if flag("--wireguard-port"): config["WgPort"] = int(flag("--wireguard-port"))
    if flag("--disable-dns"): config["DisableDNS"] = flag("--disable-dns") == "true"
    if flag("--dns-resolver-address"): config["CustomDNSAddress"] = flag("--dns-resolver-address")
    if flag("--disable-client-routes"): config["DisableClientRoutes"] = flag("--disable-client-routes") == "true"
if state.get("new_identity"): config["PrivateKey"] = "another"
state["status"] = state.get("after_up", "Connected"); save(); print("Connected")
''' % (sys.executable, KEY)


class Host:
    def __init__(self, path):
        self.path = path
        self.key_file = path / "setup_key"

    def set(self, status, url=("https", "netbird.example.org:443"), port=51820, dns=True, routes=True,
            **state):
        (self.path / "state.json").write_text(json.dumps(dict(state, status=status)))
        (self.path / "default.json").write_text(json.dumps({
            "PrivateKey": "identity", "ManagementURL": {"Scheme": url[0], "Host": url[1]},
            "WgPort": port, "DisableDNS": dns, "DisableClientRoutes": routes}))

    @property
    def config(self):
        return json.loads((self.path / "default.json").read_text())

    @property
    def status(self):
        return json.loads((self.path / "state.json").read_text())["status"]

    def calls(self):
        try:
            lines = (self.path / "calls").read_text().splitlines()
        except FileNotFoundError:
            return []
        return [c for c in map(json.loads, lines) if c[0] != "status"]


CLOUD = ("https", "api.netbird.io:443")


@pytest.fixture
def host(tmp_path, monkeypatch):
    command = tmp_path / "netbird"
    command.write_text(FAKE)
    command.chmod(0o755)
    monkeypatch.setenv("PATH", "%s:%s" % (tmp_path, os.environ["PATH"]))
    monkeypatch.setattr(gateway, "CONFIG", str(tmp_path / "default.json"))
    monkeypatch.setattr(gateway, "STATUS_WAIT", 1.0)
    monkeypatch.setattr(gateway, "DOWN_WAIT", 1.0, raising=False)
    monkeypatch.setattr(gateway, "POLL", 0.01)
    found = Host(tmp_path)
    found.key_file.write_text(KEY + "\n")
    return found


@pytest.fixture
def run(host, capsys):
    def call(mode, *extra, url=URL, port="51820", dns=True, routes=True):
        argv = [mode, "--management-url", url, "--wireguard-port", port, "--setup-key-file",
                str(host.key_file), *extra]
        argv += ["--disable-dns"] if dns else []
        argv += ["--disable-client-routes"] if routes else []
        before = signal.getsignal(signal.SIGHUP)
        capsys.readouterr()
        try:
            code = gateway.main(argv)
        finally:
            signal.signal(signal.SIGHUP, before)
        out, err = capsys.readouterr()
        assert KEY not in out + err
        return code, json.loads(out) if out else None
    return call


@pytest.mark.parametrize("status", ["NeedsLogin", "LoginFailed", "SessionExpired"])
@pytest.mark.parametrize("url", [CLOUD, ("https", "netbird.example.org:443")])
def test_req_w_2_register(run, host, status, url):
    host.set(status, url=url, port=1, dns=False, routes=False)
    assert run("registered")[0] == 1
    code, answer = run("plan")
    assert code == 0 and answer["changed"] is True and "register" in answer["comment"]
    assert host.calls() == [] and host.key_file.exists()
    code, answer = run("apply")
    assert code == 0 and answer["changed"] is True, answer
    assert host.status == "Connected" and not host.key_file.exists()
    assert host.config == {"PrivateKey": "identity", "WgPort": 51820, "DisableDNS": True,
                           "DisableClientRoutes": True, "ManagementURL": {
                               "Scheme": "https", "Host": "netbird.example.org:443"}}
    assert [c[0] for c in host.calls()] == ["up"]
    assert KEY not in json.dumps(host.calls())
    assert run("apply") == (0, {"changed": False, "comment": answer_unchanged(run)})


def answer_unchanged(run):
    return run("plan")[1]["comment"]


def test_req_w_2_key_is_removed_after_a_failure(run, host):
    host.set("NeedsLogin", up_fails=9)
    code, answer = run("apply")
    assert code == 1 and answer["changed"] is False and "login failed" in answer["comment"]
    assert not host.key_file.exists()


def test_req_w_2_registration_without_a_key(run, host):
    host.set("NeedsLogin")
    host.key_file.unlink()
    code, answer = run("apply")
    assert code == 1 and "setup key" in answer["comment"] and host.calls() == []


@pytest.mark.parametrize("url", [URL, URL + "/", URL + ":443", "https://NetBird.example.org"])
def test_req_w_3_nothing_to_do(run, host, url):
    host.set("Connected")
    for mode in ("plan", "apply"):
        code, answer = run(mode, url=url)
        assert code == 0 and answer["changed"] is False
    assert run("registered")[0] == 0 and host.calls() == []


@pytest.mark.parametrize("change,name", [({"port": "51821"}, "wireguard_port"),
                                         ({"dns": False}, "disable_dns"),
                                         ({"routes": False}, "disable_client_routes")])
def test_req_w_3_one_setting_differs(run, host, change, name):
    host.set("Connected")
    assert run("registered", **change)[0] == 0
    code, answer = run("plan", **change)
    assert code == 0 and answer["changed"] is True and name in answer["comment"]
    assert host.calls() == []
    code, answer = run("apply", **change)
    assert code == 0 and answer["changed"] is True, answer
    assert [c[0] for c in host.calls()] == ["down", "up"]
    assert "--setup-key-file" not in host.calls()[1]
    assert host.status == "Connected" and host.config["PrivateKey"] == "identity"
    assert run("apply", **change)[1]["changed"] is False


def test_req_w_3_stopped_client_is_connected_again(run, host):
    host.set("Idle", port=1)
    assert run("plan")[1]["changed"] is True
    code, answer = run("apply")
    assert code == 0 and answer["changed"] and [c[0] for c in host.calls()] == ["up"]
    assert host.config["WgPort"] == 51820


def test_req_w_5_up_fails_once_after_down(run, host):
    host.set("Connected", up_fails=1)
    code, answer = run("apply", port="51821")
    assert [c[0] for c in host.calls()] == ["down", "up", "up"]
    assert code == 0 and host.status == "Connected" and host.config["WgPort"] == 51821


def test_req_w_5_up_keeps_failing_after_down(run, host):
    host.set("Connected", up_fails=9)
    code, answer = run("apply", port="51821")
    assert code == 1 and answer["changed"] is True
    assert "NOT CONNECTED" in answer["comment"] and "netbird up" in answer["comment"]


def test_req_w_5_down_fails(run, host):
    host.set("Connected", down_fails=True)
    code, answer = run("apply", port="51821")
    assert code == 1 and host.status == "Connected" and [c[0] for c in host.calls()] == ["down"]
    assert "did not stop" in answer["comment"] and "down failed" in answer["comment"]


def test_req_w_5_slow_down_goes_on_with_up(run, host):
    """Seen with 650 resources: `down` gives up, the client stops later."""
    host.set("Connected", slow_down=True)
    code, answer = run("apply", port="51821")
    assert code == 0 and answer["changed"] is True, answer
    assert [c[0] for c in host.calls()] == ["down", "up"]
    assert host.status == "Connected" and host.config["WgPort"] == 51821


def test_req_w_5_lost_ssh_does_not_stop_the_script(run, host, monkeypatch):
    host.set("Connected")
    seen = []
    real = gateway.netbird
    monkeypatch.setattr(gateway, "netbird", lambda *a, **k: (
        seen.append((a[0], signal.getsignal(signal.SIGHUP))), real(*a, **k))[1])
    assert run("apply", port="51821")[0] == 0
    assert ("down", signal.SIG_IGN) in seen and ("up", signal.SIG_IGN) in seen


def test_req_w_5_never_deregisters():
    text = open(gateway.__file__, encoding="utf-8").read()
    assert "deregister" not in text and "rmtree" not in text


def test_req_w_6_plan_when_the_client_is_not_installed(run, host):
    (host.path / "netbird").unlink()
    os.environ["PATH"] = str(host.path)
    code, answer = run("plan")
    assert code == 0 and answer["changed"] is True and "installed" in answer["comment"]
    assert run("apply")[0] == 1


@pytest.mark.parametrize("status", ["Connected", "Idle", "Connecting", "NeedsLogin"])
def test_req_w_8_another_panel(run, host, status):
    host.set(status, url=("https", "vpn.example.net:443"))
    for mode in ("plan", "apply"):
        code, answer = run(mode)
        assert code == 1 and answer["changed"] is False and "vpn.example.net" in answer["comment"]
    assert run("registered")[0] == 0  # so that the key is not written to the host
    assert host.calls() == []


@pytest.mark.parametrize("status", ["Connected", "Idle"])
def test_req_w_8_registered_in_the_cloud(run, host, status):
    host.set(status, url=CLOUD)
    code, answer = run("apply")
    assert code == 1 and host.calls() == []


def test_req_w_8_other_scheme_or_port_is_another_panel(run, host):
    host.set("Connected", url=("http", "netbird.example.org:80"))
    assert run("apply")[0] == 1
    host.set("Connected", url=("https", "netbird.example.org:8443"))
    assert run("apply")[0] == 1


def test_req_w_9_up_that_changes_nothing_is_a_failure(run, host):
    host.set("Connected", up_lies=True)
    code, answer = run("apply", port="51821")
    assert code == 1 and "wireguard_port" in answer["comment"]


def test_req_w_9_not_connected_after_up(run, host):
    host.set("NeedsLogin", after_up="Connecting")
    code, answer = run("apply")
    assert code == 1 and "Connecting" in answer["comment"] and answer["changed"] is True


def test_req_w_9_identity_changed(run, host):
    host.set("Connected", new_identity=True)
    code, answer = run("apply", port="51821")
    assert code == 1 and "identity" in answer["comment"]


def test_req_w_9_hanging_up(run, host, monkeypatch):
    monkeypatch.setattr(gateway, "COMMAND_LIMIT", 0.5)
    host.set("NeedsLogin", up_hangs=True)
    code, answer = run("apply")
    assert code == 1 and "did not finish" in answer["comment"] and not host.key_file.exists()


@pytest.mark.parametrize("status", ["dead", "Connecting"])
def test_req_w_9_client_gives_no_clear_state(run, host, status):
    host.set(status)
    code, answer = run("apply", port="51821")
    assert code == 1 and answer["changed"] is False and host.calls() == []
    assert run("registered")[0] == 0


def test_client_that_is_still_starting(run, host):
    host.set("Connected", ready_after=3)
    assert run("apply") == (0, {"changed": False, "comment": answer_unchanged(run)})


def test_another_profile_is_an_error(run, host):
    host.set("Connected", profile="work")
    code, answer = run("apply")
    assert code == 1 and "work" in answer["comment"]


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"ManagementURL": null}'])
def test_unreadable_configuration(run, host, text):
    host.set("Connected")
    (host.path / "default.json").write_text(text)
    code, answer = run("apply")
    assert code == 1 and "default.json" in answer["comment"] and host.calls() == []


@pytest.mark.parametrize("change", [{"port": "51820"}, {"dns": 1}, {"routes": None}])
def test_configuration_with_other_types(run, host, change):
    """A new format of the client must not look like a changed setting."""
    host.set("Connected", **change)
    code, answer = run("apply")
    assert code == 1 and "default.json" in answer["comment"] and host.calls() == []


@pytest.mark.parametrize("extra", [["--surprise"], ["--wireguard-port", "0"],
                                   ["--wireguard-port", "x"], ["--management-url", "example.org"]])
def test_wrong_arguments(run, host, extra):
    host.set("Connected")
    code, answer = run("apply", *extra)
    assert code == 1 and answer["changed"] is False and host.calls() == []


ADDRESS = ("--dns-resolver-address", "127.0.0.153:5053")


def test_req_w_10_resolver_address(run, host):
    host.set("Connected")
    code, answer = run("plan", *ADDRESS)
    assert code == 0 and "dns_resolver_address: (none) -> 127.0.0.153:5053" in answer["comment"]
    assert host.calls() == []
    code, answer = run("apply", *ADDRESS)
    assert code == 0 and answer["changed"] is True, answer
    assert [c[0] for c in host.calls()] == ["down", "up"]
    assert host.config["CustomDNSAddress"] == "127.0.0.153:5053"
    assert run("apply", *ADDRESS)[1]["changed"] is False


def test_req_w_10_without_the_key_it_is_left_alone(run, host):
    host.set("Connected")
    run("apply", *ADDRESS)
    before = host.calls()
    assert run("apply")[1]["changed"] is False and host.calls() == before


def test_req_w_10_not_applied_is_a_failure(run, host):
    host.set("Connected", up_lies=True)
    code, answer = run("apply", *ADDRESS)
    assert code == 1 and "not applied: dns_resolver_address" in answer["comment"]


@pytest.mark.parametrize("text", ["127.0.0.1:5053", "127.0.0.153", "127.0.0.153:0", "localhost:5053",
                                  "127.0.0.153:70000", "[::1]:5053", ""])
def test_req_w_10_rejects(run, host, text):
    host.set("Connected")
    code, answer = run("apply", "--dns-resolver-address", text)
    assert code == 1 and "dns_resolver_address" in answer["comment"] and host.calls() == []
