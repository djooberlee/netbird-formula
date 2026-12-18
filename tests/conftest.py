import copy
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "netbird" / "files"), str(ROOT / "tests")]

import fake_netbird  # noqa: E402

MARK = "Managed by Salt"

BASE = {
    "schema_version": 1,
    "managed_marker": MARK,
    "keep_out": ["192.0.2.10"],
    "external_groups": [],
    "groups": {"gw": {}, "users": {}, "servers": {}},
    "networks": {
        "net": {
            "description": "Servers",
            "routers": [{"peer_groups": ["gw"]}],
            "resources": [
                {"name": "git.example.org", "address": "198.51.100.1", "groups": ["servers"]},
                {"name": "lan", "address": "203.0.113.0/24", "groups": ["servers"]},
                {"name": "site", "address": "*.example.org", "groups": ["servers"]},
            ],
        },
    },
    "policies": {
        "access": {
            "rules": [{"name": "all", "action": "accept", "bidirectional": False,
                       "protocol": "all", "sources": ["users"], "destinations": ["servers"]}],
        },
    },
}


@pytest.fixture
def desired():
    return copy.deepcopy(BASE)


@pytest.fixture
def fake():
    with fake_netbird.FakeNetbird() as server:
        yield server


class Result:
    def __init__(self, code, out, err):
        self.code, self.stdout, self.stderr = code, out, err
        self.json = json.loads(out)  # REQ-P-2: the whole stdout, not the last line
        self.changed, self.comment = self.json["changed"], self.json["comment"]

    @property
    def counts(self):
        return tuple(self.json[k] for k in ("create", "update", "delete"))


@pytest.fixture
def run(fake, tmp_path, capsys):
    import netbird_apply

    def call(mode, desired, token=fake_netbird.TOKEN, url=None, extra=()):
        desired_file, token_file = tmp_path / "desired.json", tmp_path / "token"
        desired_file.write_text(desired if isinstance(desired, str) else json.dumps(desired))
        if token is not None:
            token_file.write_text(token)
        capsys.readouterr()
        code = netbird_apply.main([mode, "--desired", str(desired_file), "--token-file",
                                   str(token_file), "--url", url or fake.url, *extra])
        out, err = capsys.readouterr()
        return Result(code, out, err)

    return call


@pytest.fixture
def applied(run, fake, desired):
    """The panel after a first successful run; the request log is empty again."""
    result = run("apply", desired)
    assert result.code == 0, result.comment
    fake.requests.clear()
    return fake
