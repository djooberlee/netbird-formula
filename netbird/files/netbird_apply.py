#!/usr/bin/env python3
"""Make the objects of a NetBird panel match a desired state.

  netbird_apply.py plan  --desired FILE --token-file FILE --url URL   only reads
  netbird_apply.py apply --desired FILE --token-file FILE --url URL   changes the panel

stdout: one JSON object for Salt `cmd.run` with `stateful`. stderr: the list of changes.
Exit code 0: success, changed or not. Exit code 1: refused or failed.

Standard library only, Python 3.8 or newer. The requirements (REQ-*) are in docs/internals/SPEC.md.
"""
import argparse
import calendar
import collections
import http.client
import ipaddress
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SCHEMA_VERSION = 1
TIMEOUT = 60
SHOWN_NAMES = 10
NAME_LENGTH = 255
SHORT_NAME_LENGTH = 40      # name server entries and exit nodes
EXIT_NETWORK = "0.0.0.0/0"
ALL = "All"
DEFAULT_MARKER = "Managed by Salt"
DEFAULT_LIMITS = {"max_delete": 25, "max_delete_percent": 20, "percent_min_objects": 10,
                  "allow_mass_delete": False, "token_warn_days": 30, "min_prefix": 8}
TYPES = ("group", "network", "router", "resource", "policy", "nameserver",
         "exit node", "settings")

SETTINGS = {
    "peer_login_expiration_enabled": bool, "peer_login_expiration": int,
    "peer_inactivity_expiration_enabled": bool, "peer_inactivity_expiration": int,
    "regular_users_view_blocked": bool, "groups_propagation_enabled": bool,
    "jwt_groups_enabled": bool, "jwt_groups_claim_name": str, "jwt_allow_groups": list,
    "routing_peer_dns_resolution_enabled": bool, "dns_domain": str, "network_range": str,
    "network_range_v6": str, "peer_expose_enabled": bool, "lazy_connection_enabled": bool,
    "auto_update_version": str, "auto_update_always": bool, "metrics_push_enabled": bool,
    "peer_hostname_collision_rejected": bool, "pq_mlkem_mode": str, "agent_network_only": bool,
    "local_mfa_enabled": bool,
    "dashboard_features": {"agent_network": bool},
    "extra": {
        "peer_approval_enabled": bool, "user_approval_required": bool,
        "network_traffic_logs_enabled": bool, "network_traffic_packet_counter_enabled": bool,
        "user_email_mapping_enabled": bool,
    },
}
READ_ONLY_SETTINGS = ("embedded_idp_enabled", "local_auth_disabled")
# `extra` is written as a whole; the panel requires these keys in it.
EXTRA_DEFAULTS = {"peer_approval_enabled": False, "user_approval_required": False,
                  "network_traffic_logs_enabled": False, "network_traffic_logs_groups": [],
                  "network_traffic_packet_counter_enabled": False}

ACTIONS = ("accept", "drop")
PROTOCOLS = ("all", "tcp", "udp", "icmp", "netbird-ssh")
LABEL = r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?"
DOMAIN = re.compile(r"(?:\*\.)?(?:%s\.)*[a-z0-9](?:[a-z0-9_-]{0,61}[a-z0-9])?" % LABEL)


class Refused(Exception):
    """The run stops before the first change."""

    def __init__(self, errors):
        super().__init__("; ".join(errors))


class ApiError(Exception):
    """The panel did not answer, or answered with something else than expected."""


# --- desired state ------------------------------------------------------------------------


def describe(description, marker):
    """REQ-P-10: the marker is at the end of the description."""
    return "%s | %s" % (description, marker) if description else marker


def canonical_address(text):
    """The address as the panel stores it (a host gets /32), or None when it is not valid."""
    if not isinstance(text, str):
        return None
    try:
        return str(ipaddress.IPv4Network(text))
    except ValueError:
        pass
    if len(text) > 253 or not DOMAIN.fullmatch(text) or text.split(".")[-1].isdigit():
        return None
    return text


def canonical_ip(text):
    """One IPv4 or IPv6 address as the panel stores it, or None when it is not valid."""
    try:
        return str(ipaddress.ip_address(text)) if isinstance(text, str) else None
    except ValueError:
        return None


class Validator:
    """Collects all errors instead of stopping at the first one (REQ-P-24)."""

    def __init__(self):
        self.errors = []

    def error(self, where, message):
        self.errors.append("%s: %s" % (where, message))

    def mapping(self, where, value, allowed, required=()):
        if not isinstance(value, dict):
            self.error(where, "must be a mapping")
            return {}
        for key in value:
            if key not in allowed:
                self.error(where, "unknown key %r" % (key,))
        for key in required:
            if key not in value:
                self.error(where, "key %r is missing" % key)
        return value

    def typed(self, where, data, key, kind, default=None):
        """The value if it has the right type; a missing key gives the default."""
        if key not in data:
            return default
        value = data[key]
        if isinstance(value, kind) and (kind is bool or not isinstance(value, bool)):
            return value
        self.error(where, "%s must be of type %s" % (key, kind.__name__))
        return default

    def number(self, where, data, key, default, low, high):
        value = self.typed(where, data, key, int, default)
        if not low <= value <= high:
            self.error(where, "%s must be between %d and %d" % (key, low, high))
        return value

    def strings(self, where, data, key, required=False):
        value = self.typed(where, data, key, list, [])
        if not all(isinstance(x, str) and x for x in value):
            self.error(where, "%s must be a list of names" % key)
            return []
        if required and key in data and isinstance(data[key], list) and not value:
            self.error(where, "%s must not be empty" % key)
        return sorted(set(value))

    def name(self, where, value):
        """REQ-P-41"""
        if (isinstance(value, str) and 0 < len(value) <= NAME_LENGTH and value.isprintable()
                and value == value.strip()):
            return True
        self.error(where, "name must have 1 to %d printable characters and no space at the "
                          "beginning or the end" % NAME_LENGTH)
        return False

    def named(self, where, value):
        """Items of a mapping `name: {...}` that have a valid name."""
        if not isinstance(value, dict):
            self.error(where, "must be a mapping")
            return []
        return [(k, v) for k, v in value.items() if self.name("%s %r" % (where, k), k)]


def validate(desired):
    """Return (normalised desired state with all defaults, list of errors). REQ-P-24, 33..36"""
    check = Validator()
    optional = ("managed_marker", "limits", "keep_out", "settings", "external_groups", "absent",
                "nameservers", "exit_nodes")
    if isinstance(desired, dict) and "token" in desired:
        check.error("desired state", "key 'token' does not belong here, use --token-file")
        desired = {k: v for k, v in desired.items() if k != "token"}
    required = ("schema_version", "groups", "networks", "policies")
    data = check.mapping("desired state", desired, required + optional, required)
    if not data:
        return None, check.errors or ["desired state: is empty"]
    version = data.get("schema_version")
    if "schema_version" in data and (isinstance(version, bool) or version != SCHEMA_VERSION):
        check.error("schema_version", "must be %d" % SCHEMA_VERSION)

    marker = check.typed("managed_marker", data, "managed_marker", str, DEFAULT_MARKER)
    # With an empty marker every object of the panel would look managed.
    if not marker.strip() or marker != marker.strip():
        check.error("managed_marker", "must not be empty or have spaces around it")

    out = {
        "managed_marker": marker,
        "limits": _limits(check, data.get("limits", {})),
        "keep_out": _keep_out(check, data),
        "settings": _settings(check, "settings", data.get("settings", {}), SETTINGS),
        "external_groups": check.strings("external_groups", data, "external_groups"),
        "groups": {}, "networks": {}, "policies": {}, "nameservers": {},
        "exit_nodes": {},
    }
    for name, body in check.named("groups", data.get("groups", {})):
        where = "group %r" % name
        body = check.mapping(where, {} if body is None else body, ("peers",))
        out["groups"][name] = {
            "peers": check.strings(where, body, "peers") if "peers" in body else None}
        if name == ALL:
            check.error(where, "is built in and cannot be managed")
        if name in out["external_groups"]:
            check.error(where, "is in groups and in external_groups")
    known = set(out["groups"]) | set(out["external_groups"]) | {ALL}

    for name, body in check.named("networks", data.get("networks", {})):
        out["networks"][name] = _network(check, name, body, known, out["limits"]["min_prefix"])
    for name, body in check.named("policies", data.get("policies", {})):
        out["policies"][name] = _policy(check, name, body, known)
    for name, body in check.named("nameservers", data.get("nameservers", {})):
        out["nameservers"][name] = _nameserver(check, name, body, known)

    for name, body in check.named("exit_nodes", data.get("exit_nodes", {})):
        out["exit_nodes"][name] = _exit_node(check, name, body, known)

    owners = collections.defaultdict(list)
    for name, network in out["networks"].items():
        for item in network["resources"]:
            owners[item["name"]].append(name)
    for name, networks in sorted(owners.items()):
        if len(networks) > 1:
            check.error("resource %r" % name, "name is used more than once, in: %s"
                        % ", ".join(networks))

    kinds = ("policies", "networks", "groups", "nameservers", "exit_nodes")
    absent = check.mapping("absent", data.get("absent", {}), kinds)
    out["absent"] = {}
    for kind in kinds:
        out["absent"][kind] = check.strings("absent", absent, kind)
        for name in out["absent"][kind]:
            if name in out[kind] or (kind == "groups" and name in out["external_groups"]):
                check.error("absent", "%s %r is also desired" % (kind, name))
            if kind == "groups" and name == ALL:
                check.error("absent", "group %r is built in and cannot be deleted" % name)
    return out, check.errors


def _limits(check, value):
    data = check.mapping("limits", value, DEFAULT_LIMITS)
    out = {key: check.number("limits", data, key, DEFAULT_LIMITS[key], 0, high)
           for key, high in (("max_delete", 10 ** 9), ("max_delete_percent", 100),
                             ("percent_min_objects", 10 ** 9), ("token_warn_days", 10 ** 5))}
    # REQ-P-29: below 1 the whole internet would be a resource
    out["min_prefix"] = check.number("limits", data, "min_prefix",
                                     DEFAULT_LIMITS["min_prefix"], 1, 32)
    out["allow_mass_delete"] = check.typed("limits", data, "allow_mass_delete", bool, False)
    return out


def _keep_out(check, data):
    out = []
    for item in check.strings("keep_out", data, "keep_out"):
        try:
            out.append(ipaddress.IPv4Address(item))
        except ValueError:
            check.error("keep_out", "%r is not an IPv4 address" % item)
    return out


def _settings(check, where, value, schema):
    data = check.mapping(where, value, schema)
    out = {}
    for key in data:
        kind = schema.get(key)
        if isinstance(kind, dict):
            out[key] = _settings(check, "%s.%s" % (where, key), data[key], kind)
        elif kind is list:
            out[key] = check.strings(where, data, key)
        elif kind:
            out[key] = check.typed(where, data, key, kind)
    return out


def _groups(check, where, data, key, known, required):
    names = check.strings(where, data, key, required)
    for name in names:
        if name not in known:
            check.error(where, "%s: group %r is not in groups or external_groups" % (key, name))
    return names


def _network(check, name, body, known, min_prefix):
    where = "network %r" % name
    body = check.mapping(where, body, ("description", "adopt", "routers", "resources"))
    out = {"description": check.typed(where, body, "description", str, ""),
           "adopt": check.typed(where, body, "adopt", bool, False), "routers": [], "resources": []}

    seen = set()
    for number, item in enumerate(check.typed(where, body, "routers", list, []), 1):
        spot = "%s router %d" % (where, number)
        item = check.mapping(spot, item, ("peer", "peer_groups", "metric", "masquerade", "enabled"))
        router = {"peer": check.typed(spot, item, "peer", str, ""),
                  "peer_groups": _groups(check, spot, item, "peer_groups", known, False),
                  "metric": check.number(spot, item, "metric", 9999, 1, 9999),
                  "masquerade": check.typed(spot, item, "masquerade", bool, True),
                  "enabled": check.typed(spot, item, "enabled", bool, True)}
        if bool(router["peer"]) == bool(router["peer_groups"]):
            check.error(spot, "needs either peer or peer_groups")
        key = (router["peer"], tuple(router["peer_groups"]))
        if key in seen:
            check.error(spot, "is listed more than once")
        seen.add(key)
        out["routers"].append(router)

    addresses = {}
    for number, item in enumerate(check.typed(where, body, "resources", list, []), 1):
        spot = "%s resource %d" % (where, number)
        item = check.mapping(spot, item, ("name", "address", "enabled", "groups", "description",
                                          "adopt"), ("name", "address", "groups"))
        if "name" not in item or not check.name(spot, item["name"]):
            continue
        spot = "%s resource %r" % (where, item["name"])
        address = canonical_address(item.get("address"))
        if "address" in item and address is None:
            check.error(spot, "address %r is not an IPv4 address, an IPv4 network without host "
                              "bits or a lower-case domain" % (item["address"],))
        if address is not None and "/" in address:
            prefix = int(address.split("/")[1])
            if prefix == 0 or prefix < min_prefix:  # REQ-P-29
                check.error(spot, "address %s is shorter than limits:min_prefix %d; a route for the "
                                  "whole internet is an exit node, not a resource"
                                  % (address, min_prefix))
        if address is not None and address in addresses:
            check.error(spot, "address %s is already used by %r" % (address, addresses[address]))
        addresses.setdefault(address, item["name"])
        out["resources"].append({
            "name": item["name"], "address": address,
            "enabled": check.typed(spot, item, "enabled", bool, True),
            "groups": _groups(check, spot, item, "groups", known, False),
            "description": check.typed(spot, item, "description", str, ""),
            "adopt": check.typed(spot, item, "adopt", bool, False)})
    return out


def _policy(check, name, body, known):
    where = "policy %r" % name
    body = check.mapping(where, body, ("description", "enabled", "adopt", "rules"))
    out = {"description": check.typed(where, body, "description", str, ""),
           "enabled": check.typed(where, body, "enabled", bool, True),
           "adopt": check.typed(where, body, "adopt", bool, False), "rule": None}
    if "rules" not in body:
        if not out["adopt"]:
            check.error(where, "key 'rules' is missing")
        return out
    rules = check.typed(where, body, "rules", list)
    if rules is None:
        return out
    if len(rules) != 1:
        check.error(where, "must have exactly one rule")
        return out

    where += " rule"
    needed = ("name", "action", "bidirectional", "protocol", "sources", "destinations")
    rule = check.mapping(where, rules[0], needed + ("enabled", "ports", "port_ranges"), needed)
    if "name" in rule:
        check.name(where, rule["name"])
    for key, allowed in (("action", ACTIONS), ("protocol", PROTOCOLS)):
        if key in rule and rule[key] not in allowed:
            check.error(where, "%s must be one of: %s" % (key, ", ".join(allowed)))
    ports = set()
    for port in check.typed(where, rule, "ports", list, []):
        text = "" if isinstance(port, bool) else str(port)
        if re.fullmatch(r"[0-9]{1,5}", text) and 1 <= int(text) <= 65535:
            ports.add(int(text))
        else:
            check.error(where, "port %r is not valid" % (port,))
    ranges = set()
    for item in check.typed(where, rule, "port_ranges", list, []):
        item = check.mapping(where + " port_ranges", item, ("start", "end"), ("start", "end"))
        start = check.number(where + " port_ranges", item, "start", 1, 1, 65535)
        end = check.number(where + " port_ranges", item, "end", 65535, 1, 65535)
        if start > end:
            check.error(where, "port range %d-%d is not valid" % (start, end))
        ranges.add((start, end))
    if ports and ranges:
        check.error(where, "use either ports or port_ranges")
    if (ports or ranges) and rule.get("protocol") in ("all", "icmp"):
        check.error(where, "ports are not allowed with protocol %s" % rule["protocol"])
    out["rule"] = {
        "name": rule.get("name"), "action": rule.get("action"), "protocol": rule.get("protocol"),
        "enabled": check.typed(where, rule, "enabled", bool, True),
        "bidirectional": check.typed(where, rule, "bidirectional", bool),
        "ports": [str(p) for p in sorted(ports)],
        "port_ranges": [{"start": s, "end": e} for s, e in sorted(ranges)],
        "sources": _groups(check, where, rule, "sources", known, True),
        "destinations": _groups(check, where, rule, "destinations", known, True)}
    return out


def _short_name(check, where, name):
    if len(name) > SHORT_NAME_LENGTH:
        check.error(where, "the name is longer than %d characters" % SHORT_NAME_LENGTH)


def _exit_node(check, name, body, known):
    """REQ-P-50"""
    where = "exit node %r" % name
    _short_name(check, where, name)
    body = check.mapping(where, body, ("peer", "groups", "shared_with_networks", "enabled",
                                       "description", "adopt"), ("peer", "groups"))
    if "peer" in body:
        check.name(where, body["peer"])
    return {"peer": body.get("peer"), "groups": _groups(check, where, body, "groups", known, True),
            "shared_with_networks": check.typed(where, body, "shared_with_networks", bool, False),
            "enabled": check.typed(where, body, "enabled", bool, True),
            "description": check.typed(where, body, "description", str, ""),
            "adopt": check.typed(where, body, "adopt", bool, False)}


def _nameserver(check, name, body, known):
    """REQ-P-53"""
    where = "name server entry %r" % name
    _short_name(check, where, name)
    body = check.mapping(where, body, ("servers", "groups", "domains", "search_domains", "enabled",
                                       "description", "adopt"), ("servers", "groups"))
    out = {"description": check.typed(where, body, "description", str, ""),
           "enabled": check.typed(where, body, "enabled", bool, True),
           "adopt": check.typed(where, body, "adopt", bool, False),
           "groups": _groups(check, where, body, "groups", known, True),
           "domains": check.strings(where, body, "domains"),
           "search_domains": check.typed(where, body, "search_domains", bool, False),
           "servers": []}
    for domain in out["domains"]:
        if domain.startswith("*.") or "/" in domain or canonical_address(domain) != domain:
            check.error(where, "%r is not a lower-case domain without a wildcard" % domain)
    if out["search_domains"] and not out["domains"]:
        check.error(where, "search_domains needs domains")

    servers = check.typed(where, body, "servers", list)
    if servers is not None and not 1 <= len(servers) <= 3:
        check.error(where, "must have 1 to 3 servers, not %d" % len(servers))
    for number, item in enumerate(servers or [], 1):
        spot = "%s server %d" % (where, number)
        item = check.mapping(spot, item, ("peer", "ip", "port"))
        if ("peer" in item) == ("ip" in item):
            check.error(spot, "needs either peer or ip")
            continue
        server = {"peer": item.get("peer"), "ip": None,
                  "port": check.number(spot, item, "port", 53, 1, 65535)}
        if "peer" in item:
            check.name(spot, item["peer"])
        else:
            server["ip"] = canonical_ip(item["ip"])
            if not server["ip"]:
                check.error(spot, "%r is not an IP address" % (item["ip"],))
        if server in out["servers"]:
            check.error(spot, "is listed twice")
        out["servers"].append(server)
    return out


# --- the panel ----------------------------------------------------------------------------


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


class Api:
    """The only place that talks HTTP."""

    def __init__(self, url, token):
        self.base = url.rstrip("/") + "/api"
        self.token = token
        self.opener = urllib.request.build_opener(NoRedirect)

    def request(self, method, path, body=None):
        what = "%s %s" % (method, path)
        request = urllib.request.Request(
            self.base + path, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": "Token " + self.token, "Accept": "application/json",
                     "Content-Type": "application/json", "User-Agent": "netbird-formula"})
        try:
            with self.opener.open(request, timeout=TIMEOUT) as answer:
                raw = answer.read()
        except urllib.error.HTTPError as err:
            raise ApiError("%s: status %d%s" % (what, err.code, self._reason(err)))
        except (OSError, http.client.HTTPException) as err:
            reason = getattr(err, "reason", None) or err
            lost = "" if method == "GET" else ", it is not known whether this change was made"
            raise ApiError("%s: no answer (%s: %s)%s" % (what, type(reason).__name__, reason, lost))
        if method in ("PUT", "DELETE"):
            return None
        try:
            return json.loads(raw.decode())
        except ValueError:
            raise ApiError("%s: the answer is not JSON" % what)

    def _reason(self, err):
        try:
            message = json.loads(err.read().decode())["message"]
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            return ""
        # First hide the token, then cut: half a token must not get through.
        return ", " + str(message).replace(self.token, "***")[:300]

    def get(self, path):
        return self.request("GET", path)

    def get_list(self, path, null_is_empty=False):
        """A list of objects, each with an id (REQ-P-20)."""
        answer = self.get(path)
        if answer is None and null_is_empty:
            return []
        if not isinstance(answer, list):
            raise ApiError("GET %s: the answer is not a list" % path)
        for item in answer:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
                raise ApiError("GET %s: the answer has an item without an id" % path)
        return answer

    def create(self, path, body):
        answer = self.request("POST", path, body)
        if not isinstance(answer, dict) or not isinstance(answer.get("id"), str):
            raise ApiError("POST %s: the answer has no id" % path)
        return answer["id"]


def read_panel(api):
    """REQ-P-21: everything is read before the first change."""
    raw = {"groups": api.get_list("/groups"), "peers": api.get_list("/peers"),
           "networks": api.get_list("/networks"), "policies": api.get_list("/policies"),
           "nameservers": api.get_list("/dns/nameservers"), "routes": api.get_list("/routes"),
           "resources": {}, "routers": {}}
    for network in raw["networks"]:
        path = "/networks/%s/" % quote(network["id"])
        # The panel sends null for a network without resources. Believed only if the network agrees.
        raw["resources"][network["id"]] = api.get_list(
            path + "resources", null_is_empty=not field(network, "resources", list, []))
        raw["routers"][network["id"]] = api.get_list(path + "routers")
    accounts = api.get_list("/accounts")
    if len(accounts) != 1:
        raise ApiError("GET /accounts: expected one account, got %d" % len(accounts))
    raw["account"] = accounts[0]
    return raw


def quote(text):
    return urllib.parse.quote(text, safe="")


def field(item, key, kind, default=None):
    """A typed field of an answer. The panel sends null for some empty lists and strings."""
    value = item.get(key)
    if value is None and default is not None:
        return default
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ApiError("the panel sent an object whose %r is not of type %s" % (key, kind.__name__))
    return value


def ids(item, key):
    """Ids from a list of objects."""
    return [field(x, "id", str) if isinstance(x, dict) else field({"id": x}, "id", str)
            for x in field(item, key, list, [])]


def normalise_actual(raw, marker):
    """The answers of the panel as one model: checked types, null as empty, managed flags."""
    def common(item):
        description = field(item, "description", str, "")
        return {"id": item["id"], "name": field(item, "name", str), "description": description,
                "managed": description.endswith(marker)}

    out = {"account_id": raw["account"]["id"], "settings": field(raw["account"], "settings", dict)}
    out["peers"] = [{"id": p["id"], "name": field(p, "name", str), "ip": field(p, "ip", str, "")}
                    for p in raw["peers"]]
    out["groups"] = [{"id": g["id"], "name": field(g, "name", str),
                      "issued": field(g, "issued", str, "api"), "peers": ids(g, "peers"),
                      "resources": field(g, "resources", list, [])} for g in raw["groups"]]
    out["networks"] = []
    for item in raw["networks"]:
        network = common(item)
        network["resources"] = []
        for res in raw["resources"][item["id"]]:
            address = field(res, "address", str)
            network["resources"].append(dict(
                common(res), address=canonical_address(address) or address,
                enabled=field(res, "enabled", bool), groups=ids(res, "groups")))
        network["routers"] = [{
            "id": r["id"], "peer": field(r, "peer", str, ""), "peer_groups": ids(r, "peer_groups"),
            "metric": field(r, "metric", int), "masquerade": field(r, "masquerade", bool),
            "enabled": field(r, "enabled", bool)} for r in raw["routers"][item["id"]]]
        out["networks"].append(network)
    out["policies"] = []
    for item in raw["policies"]:
        rules = field(item, "rules", list, [])
        for rule in rules:
            if not isinstance(rule, dict):
                raise ApiError("the panel sent a policy rule that is not an object")
            ids(rule, "sources"), ids(rule, "destinations")
        out["policies"].append(dict(common(item), enabled=field(item, "enabled", bool), rules=rules,
                                    checks=field(item, "source_posture_checks", list, [])))
    out["nameservers"] = []
    for item in raw["nameservers"]:
        servers = field(item, "nameservers", list, [])
        if not all(isinstance(s, dict) for s in servers):
            raise ApiError("the panel sent a name server that is not an object")
        out["nameservers"].append(dict(
            common(item), enabled=field(item, "enabled", bool),
            groups=set(field(item, "groups", list, [])),
            domains=set(field(item, "domains", list, [])),
            search_domains=field(item, "search_domains_enabled", bool),
            servers={(canonical_ip(s.get("ip")) or s.get("ip"), s.get("port")) for s in servers}))
    # The other routes of this older part of the API are never touched (REQ-P-15).
    out["exit_nodes"] = [dict(
        common(dict(r, name=r.get("network_id"))), enabled=field(r, "enabled", bool),
        peer=field(r, "peer", str, ""), groups=set(field(r, "groups", list, [])),
        masquerade=field(r, "masquerade", bool), skip_auto_apply=r.get("skip_auto_apply"),
        keep={k: r[k] for k in ("metric", "keep_route", "access_control_groups") if k in r})
        for r in raw["routes"] if r.get("network") == EXIT_NETWORK]
    return out


# --- comparing ----------------------------------------------------------------------------

# op: create, update, delete. body: what is sent, with group and network names instead of ids.
# size: how many objects a delete removes; managed: how many of them are managed, per type.
Action = collections.namedtuple("Action", "op type name id network body size managed")


class Plan:
    def __init__(self):
        self.actions = []
        self.notes = []             # skipped objects and warnings, shown in the comment
        self.warnings = []          # shown at the beginning of the comment
        self.managed = collections.Counter()    # managed objects in the panel, per type
        self.no_networks = False

    def add(self, op, kind, name, id=None, network=None, body=None, size=1, managed=None):
        self.actions.append(Action(op, kind, name, id, network, body, size, managed or {}))


class Index:
    """Finds objects of the panel by name and reports names that are not unique (REQ-P-18)."""

    def __init__(self, kind, items, errors):
        self.kind, self.errors = kind, errors
        self.items = collections.defaultdict(list)
        for item in items:
            self.items[item["name"]].append(item)
        self.reported = set()

    def get(self, name):
        found = self.items.get(name, [])
        if len(found) > 1 and name not in self.reported:
            self.reported.add(name)
            self.errors.append("%s %r: the panel has more than one with this name"
                               % (self.kind, name))
        return found[0] if found else None


def diff(desired, actual):
    """Compare and return a Plan. Raises Refused when an object may not be touched."""
    plan, errors = Plan(), []
    marker, absent = desired["managed_marker"], desired["absent"]
    groups = Index("group", actual["groups"], errors)
    peers = Index("peer", actual["peers"], errors)
    networks = Index("network", actual["networks"], errors)
    policies = Index("policy", actual["policies"], errors)
    nameservers = Index("name server entry", actual["nameservers"], errors)
    exit_nodes = Index("exit node", actual["exit_nodes"], errors)

    for network in actual["networks"]:
        plan.managed["network"] += network["managed"]
        plan.managed["router"] += len(network["routers"]) if network["managed"] else 0
        plan.managed["resource"] += sum(r["managed"] for r in network["resources"])
    plan.managed["policy"] = sum(p["managed"] for p in actual["policies"])
    plan.managed["nameserver"] = sum(n["managed"] for n in actual["nameservers"])
    plan.managed["exit node"] = sum(n["managed"] for n in actual["exit_nodes"])
    plan.no_networks = not desired["networks"] and plan.managed["network"] > 0

    def may_take(kind, name, found, wanted):
        """REQ-P-11, 12"""
        if not found["managed"] and not wanted["adopt"]:
            errors.append("%s %r exists and is not managed by this formula; set adopt: true to "
                          "take it over" % (kind, name))

    def group_ids(names):
        """Comparable ids; a group that does not exist yet equals nothing in the panel."""
        return {(groups.get(n) or {"id": ("new", n)})["id"] for n in names}

    def member(peer, group):
        """Is this peer in the group, now or after this run?"""
        return (peer["id"] in (groups.get(group) or {"peers": []})["peers"]
                or peer["name"] in (desired["groups"].get(group, {}).get("peers") or []))

    # groups
    for name in desired["external_groups"] + [ALL]:
        if not groups.get(name):
            errors.append("group %r does not exist in the panel" % name)
    for name, wanted in sorted(desired["groups"].items()):
        found = groups.get(name)
        if found and found["issued"] != "api":
            errors.append("group %r comes from the identity provider; list it in external_groups"
                          % name)
            continue
        peer_ids = None
        if wanted["peers"] is not None:
            peer_ids = []
            for peer in wanted["peers"]:
                if peers.get(peer):
                    peer_ids.append(peers.get(peer)["id"])
                else:
                    plan.notes.append("group %r: peer %r is not registered, left out" % (name, peer))
        if not found:
            plan.add("create", "group", name, body={"name": name, "peers": peer_ids or []})
        elif peer_ids is not None and set(peer_ids) != set(found["peers"]):
            plan.add("update", "group", name, found["id"],
                     body={"name": name, "peers": peer_ids, "resources": found["resources"]})

    # networks
    for name, wanted in sorted(desired["networks"].items()):
        found = networks.get(name)
        body = {"name": name, "description": describe(wanted["description"], marker)}
        if not found:
            plan.add("create", "network", name, body=body)
            continue
        may_take("network", name, found, wanted)
        if found["description"] != body["description"]:
            plan.add("update", "network", name, found["id"], body=body)

    # routers (REQ-P-17, 32)
    old_routers = []
    for name, wanted in sorted(desired["networks"].items()):
        found = networks.get(name) or {"routers": [], "managed": False}
        left, skipped = list(found["routers"]), False
        for router in wanted["routers"]:
            label = "%s/%s" % (name, router["peer"] or "+".join(router["peer_groups"]))
            peer = peers.get(router["peer"]) if router["peer"] else None
            if router["peer"] and not peer:
                skipped = True
                plan.notes.append("router %s: the peer is not registered, skipped" % label)
                continue
            peer_id, via = peer["id"] if peer else "", group_ids(router["peer_groups"])
            body = {k: router[k] for k in ("peer_groups", "metric", "masquerade", "enabled")}
            body["peer"] = peer_id
            twin = next((r for r in left if r["peer"] == peer_id and set(r["peer_groups"]) == via),
                        None)
            if not twin:
                plan.add("create", "router", label, network=name, body=body)
                continue
            left.remove(twin)
            if any(twin[k] != router[k] for k in ("metric", "masquerade", "enabled")):
                plan.add("update", "router", label, twin["id"], name, body)
        if not skipped:
            old_routers += [(name, r, found["managed"]) for r in left]

    # resources
    holders = {r["name"]: (n, r) for n in actual["networks"] for r in n["resources"]}
    moved, old_resources = set(), []
    for name, wanted in sorted(desired["networks"].items()):
        found = networks.get(name) or {"resources": []}
        here = {r["name"]: r for r in found["resources"]}
        kept = set()
        for res in sorted(wanted["resources"], key=lambda r: r["name"]):
            label = "%s/%s" % (name, res["name"])
            if _kept_out(res["address"], desired["keep_out"]):
                plan.notes.append("resource %s: %s holds a keep_out address, skipped"
                                  % (label, res["address"]))
                continue
            body = {"name": res["name"], "address": res["address"], "enabled": res["enabled"],
                    "groups": res["groups"], "description": describe(res["description"], marker)}
            twin = here.get(res["name"])
            if twin:
                kept.add(res["name"])
                may_take("resource", label, twin, res)
                if (any(twin[k] != body[k] for k in ("address", "enabled", "description"))
                        or set(twin["groups"]) != group_ids(res["groups"])):
                    plan.add("update", "resource", label, twin["id"], name, body)
                continue
            if res["name"] in holders:  # REQ-P-26: the panel refuses the same name twice
                owner, held = holders[res["name"]]
                if not held["managed"] and owner["name"] not in absent["networks"]:
                    errors.append("resource %s: the name is taken by an unmanaged resource of "
                                  "network %r" % (label, owner["name"]))
                    continue
                moved.add(held["id"])
                plan.add("delete", "resource", "%s/%s" % (owner["name"], held["name"]), held["id"],
                         owner["id"], managed={"resource": int(held["managed"])})
            plan.add("create", "resource", label, network=name, body=body)
        old_resources += [(name, r) for r in found["resources"]
                          if r["managed"] and r["name"] not in kept]

    # policies
    for name, wanted in sorted(desired["policies"].items()):
        found = policies.get(name)
        body = {"name": name, "enabled": wanted["enabled"], "rule": wanted["rule"],
                "description": describe(wanted["description"], marker)}
        if not found:
            if not wanted["rule"]:
                errors.append("policy %r has no rules in pillar and does not exist in the panel"
                              % name)
            plan.add("create", "policy", name, body=body)
            continue
        may_take("policy", name, found, wanted)
        if len(found["rules"]) != 1:
            errors.append("policy %r has %d rules in the panel, only one is supported"
                          % (name, len(found["rules"])))
            continue
        old = found["rules"][0]
        same_rule = not wanted["rule"] or _rule_key(
            wanted["rule"], group_ids(wanted["rule"]["sources"]),
            group_ids(wanted["rule"]["destinations"])) == _rule_key(
            old, _side(old, "sources", "sourceResource"),
            _side(old, "destinations", "destinationResource"))
        if not same_rule or any(found[k] != body[k] for k in ("enabled", "description")):
            body.update(old_rule=old, checks=found["checks"])
            plan.add("update", "policy", name, found["id"], body=body)

    # name servers (REQ-P-53, 54)
    for name, wanted in sorted(desired["nameservers"].items()):
        servers = set()
        missing = [s["peer"] for s in wanted["servers"] if s["peer"] and not peers.get(s["peer"])]
        for server in wanted["servers"]:
            if server["peer"] and server["peer"] not in missing:
                address = canonical_ip(peers.get(server["peer"])["ip"])
                if not address:
                    raise ApiError("the panel has no address for peer %r" % server["peer"])
                servers.add((address, server["port"]))
            elif server["ip"]:
                servers.add((server["ip"], server["port"]))
        found = nameservers.get(name)
        if found:
            may_take("name server entry", name, found, wanted)
        if missing:
            plan.notes.append("name server entry %r: peer %r is not registered, skipped"
                              % (name, missing[0]))
            continue
        if wanted["enabled"] and not wanted["domains"] and len(servers) == 1:
            plan.warnings.append("name server entry %r has only one server: if it fails, its "
                                 "clients have no DNS" % name)
        body = {"name": name, "description": describe(wanted["description"], marker),
                "enabled": wanted["enabled"], "groups": wanted["groups"],
                "domains": wanted["domains"], "primary": not wanted["domains"],
                "search_domains_enabled": wanted["search_domains"],
                "nameservers": [{"ip": ip, "ns_type": "udp", "port": port}
                                for ip, port in sorted(servers)]}
        if not found:
            plan.add("create", "nameserver", name, body=body)
        elif (found["servers"] != servers or found["groups"] != group_ids(wanted["groups"])
              or found["domains"] != set(wanted["domains"])
              or found["description"] != body["description"]
              or any(found[k] != wanted[k] for k in ("enabled", "search_domains"))):
            plan.add("update", "nameserver", name, found["id"], body=body)

    # exit nodes (REQ-P-50 to 56)
    goes_direct = ("exit node %r is switched off or deleted: people who use it go out directly, "
                   "with their own address")
    for name, wanted in sorted(desired["exit_nodes"].items()):
        found, peer = exit_nodes.get(name), peers.get(wanted["peer"])
        if found:
            may_take("exit node", name, found, wanted)
        if not peer:
            plan.notes.append("exit node %r: peer %r is not registered, skipped"
                              % (name, wanted["peer"]))
            continue
        for network, content in sorted(desired["networks"].items()):
            if not wanted["shared_with_networks"] and any(
                    r["peer"] == peer["name"] or any(member(peer, g) for g in r["peer_groups"])
                    for r in content["routers"]):
                errors.append("exit node %r: its peer is a gateway of network %r, so its users "
                              "reach the resources there past the policies; set "
                              "shared_with_networks: true if you want this" % (name, network))
        body = {"network_id": name, "network": EXIT_NETWORK, "peer": peer["id"],
                "description": describe(wanted["description"], marker), "metric": 9999,
                "keep_route": False, "masquerade": True, "skip_auto_apply": True,
                "enabled": wanted["enabled"], "groups": wanted["groups"]}
        if not found:
            plan.add("create", "exit node", name, body=body)
            continue
        if found["enabled"] and not wanted["enabled"]:
            plan.warnings.append(goes_direct % name)
        if (found["groups"] != group_ids(wanted["groups"])
                or any(found[k] != body[k] for k in ("description", "peer", "enabled", "masquerade",
                                                     "skip_auto_apply"))):
            plan.add("update", "exit node", name, found["id"], body=dict(body, **found["keep"]))

    # settings
    new = _merged_settings(actual["settings"], desired["settings"])
    if new is not None:
        plan.add("update", "settings", "account", actual["account_id"], body=new)

    # deletes, in reverse order
    for item in sorted(actual["exit_nodes"], key=lambda n: n["name"]):
        if item["name"] in absent["exit_nodes"]:
            exit_nodes.get(item["name"])
            if item["enabled"]:
                plan.warnings.append(goes_direct % item["name"])
            plan.add("delete", "exit node", item["name"], item["id"],
                     managed={"exit node": int(item["managed"])})
        elif item["managed"] and item["name"] not in desired["exit_nodes"]:
            errors.append("exit node %r is not in the pillar; to delete it, list it in absent"
                          % item["name"])
    for item in sorted(actual["nameservers"], key=lambda n: n["name"]):
        if item["name"] in absent["nameservers"]:
            nameservers.get(item["name"])
        elif not item["managed"] or item["name"] in desired["nameservers"]:
            continue
        plan.add("delete", "nameserver", item["name"], item["id"],
                 managed={"nameserver": int(item["managed"])})
    for policy in sorted(actual["policies"], key=lambda p: p["name"]):
        if policy["name"] in absent["policies"]:
            policies.get(policy["name"])
        elif not policy["managed"] or policy["name"] in desired["policies"]:
            continue
        plan.add("delete", "policy", policy["name"], policy["id"],
                 managed={"policy": int(policy["managed"])})
    for name, res in sorted(old_resources, key=lambda x: (x[0], x[1]["name"])):
        if res["id"] not in moved:
            plan.add("delete", "resource", "%s/%s" % (name, res["name"]), res["id"],
                     networks.get(name)["id"], managed={"resource": 1})
    names = {x["id"]: x["name"] for x in actual["peers"] + actual["groups"]}
    for name, router, managed in old_routers:
        via = [router["peer"]] if router["peer"] else router["peer_groups"]
        plan.add("delete", "router", "%s/%s" % (name, "+".join(sorted(names.get(v, v) for v in via))),
                 router["id"], networks.get(name)["id"], managed={"router": int(managed)})
    for network in sorted(actual["networks"], key=lambda n: n["name"]):
        name = network["name"]
        rest = [r for r in network["resources"] if r["id"] not in moved]
        if name in absent["networks"]:
            networks.get(name)
        elif not network["managed"] or name in desired["networks"]:
            continue
        else:
            foreign = sorted(r["name"] for r in rest if not r["managed"])
            if foreign:  # REQ-P-19
                errors.append("network %r left the pillar but holds unmanaged resources (%s); "
                              "list it in absent to delete them too" % (name, shorten(foreign)))
        plan.add("delete", "network", name, network["id"],
                 size=1 + len(rest) + len(network["routers"]),
                 managed={"network": int(network["managed"]),
                          "router": len(network["routers"]) if network["managed"] else 0,
                          "resource": sum(r["managed"] for r in rest)})
    for name in absent["groups"]:
        found = groups.get(name)
        if found and found["issued"] != "api":
            errors.append("group %r comes from the identity provider and cannot be deleted" % name)
        elif found:
            plan.add("delete", "group", name, found["id"])

    if errors:
        raise Refused(errors)
    return plan


def _kept_out(address, keep_out):
    """REQ-P-25"""
    try:
        network = ipaddress.IPv4Network(address)
    except ValueError:
        return False
    return any(ip in network for ip in keep_out)


def _side(rule, key, resource_key):
    """Group ids of one side of an existing rule; a direct resource equals no group."""
    return {("resource",)} if rule.get(resource_key) else set(ids(rule, key))


def _rule_key(rule, sources, destinations):
    """What is compared of a policy rule, lists as sets (REQ-P-30)."""
    ranges = {(r.get("start"), r.get("end")) for r in rule.get("port_ranges") or []}
    return ([rule.get(k) for k in ("name", "enabled", "action", "bidirectional", "protocol")],
            {str(p) for p in rule.get("ports") or []}, ranges, sources, destinations)


def _merged_settings(actual, wanted):
    """The complete settings to write back (REQ-P-35), or None when nothing differs."""
    def equal(old, new):
        if isinstance(new, list):
            return isinstance(old, list) and set(old) == set(new)
        return old == new and type(old) is type(new)

    out = {k: v for k, v in actual.items() if k not in READ_ONLY_SETTINGS}
    changed = False
    for key, value in wanted.items():
        if isinstance(value, dict):
            old = actual.get(key) or {}
            if not all(k in old and equal(old[k], v) for k, v in value.items()):
                changed = True
                out[key] = dict(EXTRA_DEFAULTS if key == "extra" else {}, **old)
                out[key].update(value)
        elif key not in actual or not equal(actual[key], value):
            changed = True
            out[key] = value
    return out if changed else None


def check_guards(plan, limits):
    """REQ-P-22, 23: the reasons to refuse this plan."""
    if limits["allow_mass_delete"]:
        return []
    errors = []
    if plan.no_networks:
        errors.append("pillar has no networks but the panel has %d managed ones"
                      % plan.managed["network"])
    deletes = [a for a in plan.actions if a.op == "delete"]
    total = sum(a.size for a in deletes)
    if total > limits["max_delete"]:
        errors.append("%d objects would be deleted, max_delete is %d"
                      % (total, limits["max_delete"]))
    for kind in TYPES:
        count, have = sum(a.managed.get(kind, 0) for a in deletes), plan.managed[kind]
        if have <= limits["percent_min_objects"]:
            continue  # one policy of three is not a mass delete; max_delete still applies
        if count * 100 > have * limits["max_delete_percent"]:
            errors.append("%d of %d managed objects of type %s would be deleted, "
                          "max_delete_percent is %d%%"
                          % (count, have, kind, limits["max_delete_percent"]))
    if errors:
        errors.append("would delete: " + "; ".join(summary(deletes)))
        errors.append("if this is intended, set limits:allow_mass_delete: true for one run")
    return errors


# --- output -------------------------------------------------------------------------------


def shorten(names, separator=", "):
    text = separator.join(names[:SHOWN_NAMES])
    return text if len(names) <= SHOWN_NAMES else "%s ... and %d more" % (
        text, len(names) - SHOWN_NAMES)


def grouped(actions):
    out = collections.OrderedDict()
    for action in actions:
        label = action.name
        if action.size > 1:
            label += " (with %d objects in it)" % (action.size - 1)
        out.setdefault((action.op, action.type), []).append(label)
    return out


def summary(actions):
    return ["%s %s: %s" % (op, kind, shorten(names))
            for (op, kind), names in grouped(actions).items()]


def render(actions):
    """REQ-P-2: one line per change, at most 10 names per type and action."""
    lines = []
    for (op, kind), names in grouped(actions).items():
        lines += ["%s %s %s" % (op, kind, name) for name in names[:SHOWN_NAMES]]
        if len(names) > SHOWN_NAMES:
            lines.append("%s %s ... and %d more" % (op, kind, len(names) - SHOWN_NAMES))
    return lines


def count(actions):
    return {op: sum(a.size for a in actions if a.op == op) for op in ("create", "update", "delete")}


# --- applying -----------------------------------------------------------------------------


class Executor:
    """Sends the actions in order; knows the ids of objects created on the way."""

    def __init__(self, api, actual):
        self.api, self.account = api, actual["account_id"]
        self.groups = {g["name"]: g["id"] for g in actual["groups"]}
        self.networks = {n["name"]: n["id"] for n in actual["networks"]}

    def group_ids(self, names):
        return [self.groups[n] for n in names]

    def run(self, action):
        kind, body = action.type, action.body
        if kind == "settings":
            self.api.request("PUT", "/accounts/" + quote(self.account), {"settings": body})
            return
        if kind in ("router", "resource"):
            network = action.network if action.op == "delete" else self.networks[action.network]
            path = "/networks/%s/%ss" % (quote(network), kind)
        else:
            path = {"group": "/groups", "network": "/networks", "policy": "/policies",
                    "nameserver": "/dns/nameservers", "exit node": "/routes"}[kind]
        if action.op == "delete":
            self.api.request("DELETE", "%s/%s" % (path, quote(action.id)))
            return
        if kind in ("resource", "nameserver", "exit node"):
            body = dict(body, groups=self.group_ids(body["groups"]))
        elif kind == "router":
            body = dict(body, peer_groups=self.group_ids(body["peer_groups"]))
        elif kind == "policy":
            body = self.policy_body(body)
        if action.op == "update":
            self.api.request("PUT", "%s/%s" % (path, quote(action.id)), body)
            return
        new_id = self.api.create(path, body)
        if kind == "group":
            self.groups[action.name] = new_id
        elif kind == "network":
            self.networks[action.name] = new_id

    def policy_body(self, body):
        """REQ-P-35: keep the rule id, its description and the posture checks."""
        out = {k: body[k] for k in ("name", "enabled", "description")}
        rule, old = {}, body.get("old_rule")
        if old:
            out["source_posture_checks"] = body["checks"]
            rule = dict(old)
            for side, resource in (("sources", "sourceResource"),
                                   ("destinations", "destinationResource")):
                if body["rule"] or not rule.get(resource):
                    rule.pop(resource, None)
                    rule[side] = ids(old, side)
                else:
                    rule.pop(side, None)
        if body["rule"]:
            rule.update(body["rule"], sources=self.group_ids(body["rule"]["sources"]),
                        destinations=self.group_ids(body["rule"]["destinations"]))
        out["rules"] = [rule]
        return out


# --- token --------------------------------------------------------------------------------


def read_token(path):
    """REQ-P-5. The content never gets into a message."""
    try:
        with open(path, encoding="ascii") as handle:
            token = handle.read().strip()
    except OSError as err:
        raise Refused(["cannot read the token file: %s" % err.strerror])
    except ValueError:
        token = ""
    if not re.fullmatch(r"[!-~]+", token):
        raise Refused(["the token file is empty or does not hold one token"])
    return token


def timestamp(text):
    """Seconds of an RFC 3339 time, which may have nanoseconds."""
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(?:Z|([+-])(\d\d):(\d\d))",
                         text)
    if not match:
        raise ValueError("not a time")
    seconds = calendar.timegm(time.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S"))
    if match.group(2):
        offset = int(match.group(3)) * 3600 + int(match.group(4)) * 60
        seconds -= offset if match.group(2) == "+" else -offset
    return seconds


def token_note(api, warn_days):
    """REQ-P-28. Returns (warning for the beginning of the comment, note for its end)."""
    try:
        me = next(u for u in api.get_list("/users") if u.get("is_current") is True)
        tokens = api.get_list("/users/%s/tokens" % quote(me["id"]))
        # The token of this run was used last; on a tie assume the one that expires first.
        used = [(-timestamp(t["last_used"]) if t.get("last_used") else 0,
                 timestamp(t["expiration_date"])) for t in tokens]
        days = int((min(used)[1] - time.time()) // 86400)
    except (ApiError, StopIteration, KeyError, TypeError, ValueError):
        return "", "the expiry date of the token could not be read"
    if days < warn_days:
        return "WARNING: the API token expires in %d days. " % days, ""
    return "", ""


# --- main ---------------------------------------------------------------------------------


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refused(["wrong arguments: %s" % message])


class Run:
    """One run; keeps what was done so that every way out can report it (REQ-P-3)."""

    def __init__(self):
        self.token = ""
        self.done = []

    def clean(self, text):
        return text.replace(self.token, "***") if self.token else text

    def log(self, lines):
        for line in lines:
            print(self.clean(line), file=sys.stderr)

    def finish(self, code, changed, comment, counts):
        result = dict(counts, changed=changed, comment=self.clean(comment))
        print(json.dumps(result, sort_keys=True))
        return code

    def execute(self, argv):
        parser = Parser(description="Make the objects of a NetBird panel match a desired state.")
        parser.add_argument("mode", choices=("plan", "apply"))
        parser.add_argument("--desired", required=True, metavar="FILE", help="- means stdin")
        parser.add_argument("--token-file", required=True, metavar="FILE")
        parser.add_argument("--url", required=True, help="for example https://netbird.example.org")
        args = parser.parse_args(argv)
        if not re.match(r"https?://[^/]", args.url):
            raise Refused(["--url must start with https:// or http://"])

        self.token = read_token(args.token_file)
        source = "stdin" if args.desired == "-" else args.desired
        try:
            if args.desired == "-":
                raw = sys.stdin.buffer.read()
            else:
                with open(args.desired, "rb") as handle:
                    raw = handle.read()
            data = json.loads(raw.decode("utf-8"))
        except OSError as err:
            raise Refused(["cannot read %s: %s" % (source, err.strerror)])
        except ValueError as err:
            raise Refused(["%s is not valid JSON: %s" % (source, err)])
        desired, errors = validate(data)
        if errors:
            raise Refused(errors)

        api = Api(args.url, self.token)
        actual = normalise_actual(read_panel(api), desired["managed_marker"])
        plan = diff(desired, actual)
        warning, note = token_note(api, desired["limits"]["token_warn_days"])
        errors = check_guards(plan, desired["limits"])
        if errors:
            raise Refused(errors)

        self.log(render(plan.actions))
        counts = count(plan.actions)
        if not plan.actions:
            text = "The panel matches the pillar"
        else:
            text = "The panel %s: create %d, update %d, delete %d" % (
                "would change" if args.mode == "plan" else "was changed",
                counts["create"], counts["update"], counts["delete"])
        if args.mode == "apply":
            self.apply(Executor(api, actual), plan.actions)
        warning += "".join("WARNING: %s. " % w for w in plan.warnings)
        notes = plan.notes + ([note] if note else [])
        if notes:
            text += ". Note: " + shorten(notes, "; ")
        return self.finish(0, bool(plan.actions), warning + text, counts)

    def apply(self, executor, actions):
        for action in actions:
            try:
                executor.run(action)
            except ApiError as err:  # REQ-P-27
                raise ApiError("stopped at %s %s %s: %s. Not attempted: %d" % (
                    action.op, action.type, action.name, err, len(actions) - len(self.done) - 1))
            self.done.append(action)

    def fail(self, message):
        if self.done:
            self.log(["done before the failure:"] + ["%s %s %s" % a[:3] for a in self.done])
            message += ". Already done: " + "; ".join(summary(self.done))
        return self.finish(1, bool(self.done), message, count(self.done))


def main(argv):
    run = Run()
    try:
        return run.execute(argv)
    except Refused as err:
        return run.fail("Refused, nothing was changed: %s" % err)
    except ApiError as err:
        return run.fail("Failed: %s" % err)
    except Exception as err:  # no traceback: it could show the token
        return run.fail("Failed: unexpected %s: %s" % (type(err).__name__, err))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
