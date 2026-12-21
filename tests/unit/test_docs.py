"""REQ-G-10: the documents for users match the code."""
import ast
import copy
import json
import pathlib
import re

import pytest

import netbird_apply
import render

DOCS = render.ROOT / "docs"
SCRIPTS = sorted((render.ROOT / "netbird" / "files").glob("*.py"))
STATES = {"server": ("docker-compose.yml.jinja", "config.yaml.jinja", "dashboard.env.jinja"),
          "gateway": (), "panel": (),
          "user_sync_authentik": ("netbird-user-sync-authentik.env.jinja", "netbird-user-sync-authentik.service.jinja",
                        "netbird-user-sync-authentik.timer.jinja")}


def example():
    pillar = render.pillar_example()
    # What the example does not show, so that the validator also looks inside these.
    pillar["netbird"]["panel"]["policies"]["ports"] = {"rules": [{"port_ranges": [{}]}]}
    pillar["netbird"]["panel"]["settings"]["dashboard_features"] = {}
    return pillar


# --- what the code knows ------------------------------------------------------------------


class Recorder(dict):
    """A pillar that remembers which keys were read and with which default."""

    def __init__(self, data, path, seen):
        super().__init__((k, Recorder(v, path + ":" + k, seen) if isinstance(v, dict) else v)
                         for k, v in data.items())
        self.path, self.seen = path, seen

    def _note(self, key, default=None):
        path = self.path + ":" + key
        if self.seen.get(path) is None:
            self.seen[path] = default

    def __getitem__(self, key):
        self._note(key)
        return super().__getitem__(key)

    def __contains__(self, key):
        self._note(key)
        return super().__contains__(key)

    def get(self, key, default=None):
        self._note(key, default)
        return super().get(key, default)


def render_all(state, pillar):
    render.sls_text(state, pillar)
    for name in STATES[state]:
        render.managed_file(name, pillar)


def without(pillar, path):
    out = copy.deepcopy(pillar)
    *parents, last = path.split(":")
    part = out
    for key in parents:
        part = part[key]
    part.pop(last, None)
    return out


def keys_of_states():
    """path -> (default, required) of every key that a state or template reads."""
    out, pillar = {}, example()
    for state in STATES:
        seen = {}
        render_all(state, {"netbird": Recorder(pillar["netbird"], "netbird", seen)})
        for path, default in seen.items():
            if path.count(":") < 2:
                continue        # netbird:server and the like are sections
            try:
                render_all(state, without(pillar, path))
                required = False
            except render.RaisedInTemplate:
                required = True
            old = out.get(path, (None, False))
            out[path] = (old[0] if default is None else default, old[1] or required)
    sources = "".join(p.read_text() for p in (render.ROOT / "netbird").rglob("*")
                      if p.suffix in (".sls", ".jinja"))
    for path, default in re.findall(r"pillar\.get'\]\('(netbird:[\w:]+)', ([^)]+)\)", sources):
        out[path] = (ast.literal_eval(default), out[path][1])
    return out


SPOTS = ((r"desired state", "netbird:panel"), (r"limits", "netbird:panel:limits"),
         (r"settings", "netbird:panel:settings"),
         (r"settings\.(\w+)", r"netbird:panel:settings:\1"),
         (r"absent", "netbird:panel:absent"), (r"group '.*'", "netbird:panel:groups:<name>"),
         (r"network '[^']*'", "netbird:panel:networks:<name>"),
         (r"network '.*' router \d+", "netbird:panel:networks:<name>:routers[]"),
         (r"network '.*' resource \d+", "netbird:panel:networks:<name>:resources[]"),
         (r"policy '[^']*'", "netbird:panel:policies:<name>"),
         (r"policy '.*' rule", "netbird:panel:policies:<name>:rules[]"),
         (r"policy '.*' rule port_ranges", "netbird:panel:policies:<name>:rules[]:port_ranges[]"),
         (r"name server entry '[^']*'", "netbird:panel:nameservers:<name>"),
         (r"name server entry '.*' server \d+", "netbird:panel:nameservers:<name>:servers[]"),
         (r"exit node '[^']*'", "netbird:panel:exit_nodes:<name>"))


def keys_of_validator():
    """path -> required, for every key that the validator accepts."""
    out = {}

    class Watched(netbird_apply.Validator):
        def mapping(self, where, value, allowed, required=()):
            path, = [re.sub(pattern, to, where) for pattern, to in SPOTS
                     if re.fullmatch(pattern, where)]
            for key in allowed:
                if key != "schema_version":     # added by the state
                    out[path + ":" + key] = key in required
            return super().mapping(where, value, allowed, required)

    desired = {k: v for k, v in example()["netbird"]["panel"].items() if k not in ("token", "url")}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(netbird_apply, "Validator", Watched)
        netbird_apply.validate(dict(desired, schema_version=1))
    return out


def keys_of_example():
    out = set()

    def walk(value, path):
        if isinstance(value, dict):
            named = re.fullmatch(r"netbird:panel:(groups|networks|policies|nameservers|exit_nodes)", path)
            for key, inner in value.items():
                inner_path = path + ":" + ("<name>" if named else key)
                if not named:
                    out.add(inner_path)
                walk(inner, inner_path)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    walk(item, path + "[]")

    for section, data in render.pillar_example()["netbird"].items():
        walk(data, "netbird:" + section)
    return out


def defaults_of_validator():
    """The defaults of the script, read from what it makes of the shortest valid input."""
    group = {"g": {}}
    rule = {"name": "r", "action": "accept", "bidirectional": False, "protocol": "all",
            "sources": ["g"], "destinations": ["g"]}
    out, errors = netbird_apply.validate({
        "schema_version": 1, "groups": group,
        "networks": {"n": {"routers": [{"peer": "p"}], "resources": [
            {"name": "r", "address": "192.0.2.1", "groups": ["g"]}]}},
        "policies": {"p": {"rules": [rule]}},
        "nameservers": {"d": {"servers": [{"ip": "192.0.2.1"}], "groups": ["g"]}},
        "exit_nodes": {"e": {"peer": "p", "groups": ["g"]}}})
    assert not errors
    network, policy, dns = out["networks"]["n"], out["policies"]["p"], out["nameservers"]["d"]
    found = {"netbird:panel": {"managed_marker": out["managed_marker"],
                               "keep_out": [], "external_groups": out["external_groups"]},
             "netbird:panel:limits": out["limits"], "netbird:panel:absent": out["absent"],
             "netbird:panel:networks:<name>": {k: network[k] for k in ("description", "adopt")},
             "netbird:panel:networks:<name>:routers[]": {
                 k: network["routers"][0][k] for k in ("metric", "masquerade", "enabled")},
             "netbird:panel:networks:<name>:resources[]": {
                 k: network["resources"][0][k] for k in ("enabled", "description", "adopt")},
             "netbird:panel:policies:<name>": {
                 k: policy[k] for k in ("description", "enabled", "adopt")},
             "netbird:panel:policies:<name>:rules[]": {"enabled": policy["rule"]["enabled"]},
             "netbird:panel:nameservers:<name>": {
                 k: dns[k] for k in ("domains", "search_domains", "enabled", "description", "adopt")},
             "netbird:panel:exit_nodes:<name>": {
                 k: v for k, v in out["exit_nodes"]["e"].items() if k not in ("peer", "groups")},
             "netbird:panel:nameservers:<name>:servers[]": {"port": dns["servers"][0]["port"]}}
    return {path + ":" + key: value for path, keys in found.items() for key, value in keys.items()}


# --- what the documents say ---------------------------------------------------------------


def rows(text):
    """(heading, cells) of every table row, without the heads of the tables."""
    heading = ""
    for line in text.splitlines():
        if line.startswith("#"):
            heading = line.lstrip("# ").strip()
        elif line.startswith("|") and not re.match(r"\|[ |:-]+\|$", line):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells[0].startswith("`"):
                yield heading, cells


def documented_keys():
    out = {}
    for heading, cells in rows((DOCS / "pillar.md").read_text()):
        if heading.startswith("`netbird:"):
            assert len(cells) == 6, cells
            path = "%s:%s" % (heading.strip("`"), cells[0].strip("`"))
            assert path not in out, "%s is described twice" % path
            out[path] = dict(zip(("type", "default", "required", "example", "meaning"), cells[1:]))
    return out


def test_req_g_10_every_pillar_key_is_described_and_no_other():
    known = set(keys_of_states()) | set(keys_of_validator()) | keys_of_example()
    described = set(documented_keys())
    assert sorted(known - described) == [], "not in docs/pillar.md"
    assert sorted(described - known) == [], "in docs/pillar.md, but not in the code"


def test_req_g_10_required_keys():
    states, validator = keys_of_states(), keys_of_validator()
    for path, row in documented_keys().items():
        required = validator.get(path, False) or states.get(path, (None, False))[1]
        assert row["required"].startswith("yes" if required else "no"), path


def test_req_g_10_defaults():
    expected = {path: default for path, (default, _) in keys_of_states().items()
                if default is not None}
    expected.update(defaults_of_validator())
    for path, row in documented_keys().items():
        if path in expected:
            assert row["default"] == "`%s`" % json.dumps(expected[path]), path
        else:
            assert "`" not in row["default"], "%s: the code has no such default" % path


# Texts with a space in the scripts that are not messages.
NOT_MESSAGES = {
    "%s | %s", "Managed by Salt",           # descriptions in the panel
    "op type name id network body size managed", "not a time",      # never shown
    "Token ", "Bearer ",                    # HTTP headers
    " (with %d objects in it)", "%s ... and %d more", "%s %s ... and %d more",  # lists of changes
    # where in the pillar an error is
    "desired state", "group %r", "network %r", "%s router %d", "%s resource %d", "%s resource %r",
    "resource %r", "policy %r", " rule", " port_ranges",
    "exit node", "exit node %r", "name server entry", "name server entry %r", "%s server %d",
}


def messages_of_scripts():
    out = set()
    for path in SCRIPTS:
        tree = ast.parse(path.read_text())
        skip = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                skip.add(id(node.value))    # docstrings
            if isinstance(node, ast.keyword) and node.arg in ("help", "description"):
                skip.add(id(node.value))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str) and " " in node.value
                    and id(node) not in skip and node.value not in NOT_MESSAGES
                    and re.search("[a-z]{2}", re.sub("%[a-z]", "", node.value))):
                out.add(node.value)
    return out


def messages_of_states():
    out, folder = set(), render.ROOT / "netbird"
    for path in [*folder.glob("*.sls"), *folder.glob("*.jinja")]:
        for call in re.findall(r"raise\((.+?)\) ?[-}]", path.read_text()):
            out.add("".join(part.strip("'") if part.startswith("'") else "%s"
                            for part in re.split(r" ~ ", call)))
    pillar = render.pillar_example()
    server = render.sls("server", pillar)
    out.add(server["netbird_server_docker"][1]["name"])
    assert "does not answer" in server["netbird_server_answers"][1]["name"]
    out.add("%s does not answer")
    for state, state_id in (("panel", "netbird_panel_apply"), ("gateway", "netbird_gateway_client")):
        test_name = render.sls(state, pillar)[state_id][1]["stateful"][0]["test_name"]
        out.add(json.loads(re.search(r"\{.*\}", test_name).group())["comment"])
    return out


def pattern(message):
    """Variable parts are written as <name> in the document, with or without quotes."""
    parts = re.split(r"%[srdg]", message.strip())
    return re.compile(r"'?<[^<>]+>'?".join(re.escape(p.replace("%%", "%")) for p in parts))


def code_spans(text):
    return [" ".join(s.split()) for s in re.findall(r"`([^`]+)`", re.sub("```.*?```", "", text, flags=re.S))]


def test_req_g_10_every_message_is_explained():
    spans = code_spans((DOCS / "troubleshooting.md").read_text())
    missing = [m for m in sorted(messages_of_scripts() | messages_of_states())
               if not any(pattern(m).search(s) for s in spans)]
    assert missing == [], "not in docs/troubleshooting.md"


def test_req_g_10_no_message_is_explained_that_does_not_exist():
    known = [pattern(m) for m in messages_of_scripts() | messages_of_states()]
    for heading, cells in rows((DOCS / "troubleshooting.md").read_text()):
        text = code_spans(cells[0])[0]
        assert any(p.search(text) for p in known), text


def anchor(heading):
    text = re.sub(r"[^\w\- ]", "", heading.lower())
    return text.replace(" ", "-")


def test_links_between_the_documents():
    for path in [render.ROOT / "README.md", render.ROOT / "AGENTS.md", *DOCS.rglob("*.md")]:
        for link in re.findall(r"\]\(([^)]+)\)", path.read_text()):
            if "://" in link:
                continue
            name, _, part = link.partition("#")
            target = path if not name else pathlib.Path(path.parent, name)
            assert target.exists(), "%s: %s" % (path, link)
            if part:
                heads = re.findall(r"^#+ (.+)$", target.read_text(), flags=re.M)
                assert part in {anchor(h) for h in heads}, "%s: %s" % (path, link)
