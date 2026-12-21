"""In-memory fake of the NetBird panel API (0.85.1), only what the formula uses.

It copies the behaviour that can hurt: PUT resets what is missing, hosts come back with /32,
resource names are unique in the account, a policy drops unknown group ids silently.
"""
import copy
import ipaddress
import itertools
import json
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "nbp_fakeTokenForTests0123456789abcdefghij"

DEFAULT_SETTINGS = {
    "peer_login_expiration_enabled": True,
    "peer_login_expiration": 86400,
    "peer_inactivity_expiration_enabled": False,
    "peer_inactivity_expiration": 600,
    "regular_users_view_blocked": True,
    "groups_propagation_enabled": True,
    "jwt_groups_enabled": False,
    "jwt_groups_claim_name": "",
    "jwt_allow_groups": [],
    "routing_peer_dns_resolution_enabled": True,
    "dns_domain": "",
    "network_range": "100.64.0.0/16",
    "peer_expose_enabled": False,
    "peer_expose_groups": [],
    "lazy_connection_enabled": False,
    "embedded_idp_enabled": True,
    "local_auth_disabled": False,
    "extra": {
        "peer_approval_enabled": False,
        "user_approval_required": False,
        "network_traffic_logs_enabled": True,
        "network_traffic_logs_groups": [],
        "network_traffic_packet_counter_enabled": False,
    },
}
READ_ONLY_SETTINGS = ("embedded_idp_enabled", "local_auth_disabled")


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def server_bind(self):  # without the slow reverse DNS lookup of HTTPServer
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


class Reject(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def zero(value):
    """What the panel stores for a key that is missing in PUT."""
    if isinstance(value, dict):
        return {k: zero(v) for k, v in value.items()}
    return type(value)()


class FakeNetbird:
    def __init__(self):
        self._ids = itertools.count(1)
        self.requests = []          # (method, path, body)
        self.failures = []          # see fail()
        self.instance_failures = 0  # so many answers of /api/instance are 502
        self.groups, self.peers, self.networks = {}, {}, {}
        self.resources, self.routers, self.policies = {}, {}, {}
        self.nameservers, self.routes = {}, {}
        self.settings = copy.deepcopy(DEFAULT_SETTINGS)
        self.users = [{"id": "svc|1", "name": "salt", "is_current": True, "is_service_user": True,
                       "role": "admin", "email": "", "auto_groups": [], "is_blocked": False}]
        self.tokens = [{"id": "t1", "name": "salt", "expiration_date": "2099-01-01T00:00:00Z",
                        "last_used": "2026-01-01T00:00:00.123456789Z"}]
        self.add_group("All")
        self.server = None

    # --- building a state directly, without HTTP ---

    def new_id(self, prefix):
        return "%s%d" % (prefix, next(self._ids))

    def add_group(self, name, issued="api", peers=(), resources=()):
        gid = self.new_id("g")
        self.groups[gid] = {"id": gid, "name": name, "issued": issued, "peers": list(peers),
                            "resources": list(resources)}
        return gid

    def add_peer(self, name, ip=None):
        pid = self.new_id("p")
        self.peers[pid] = {"id": pid, "name": name, "ip": ip or "100.64.0.%d" % len(self.peers)}
        return pid

    def add_route(self, name, peer, groups, network="0.0.0.0/0", description="", **fields):
        rid = self.new_id("rt")
        self.routes[rid] = dict({
            "id": rid, "network_id": name, "network": network, "description": description,
            "peer": peer, "groups": list(groups), "enabled": True, "masquerade": True,
            "metric": 9999, "keep_route": False, "skip_auto_apply": True, "domains": None,
            "network_type": "IPv4"}, **fields)
        return rid

    def add_nameserver(self, name, servers, groups, description="", domains=(), enabled=True,
                       search=False):
        nid = self.new_id("ns")
        self.nameservers[nid] = {
            "id": nid, "name": name, "description": description, "enabled": enabled,
            "nameservers": [{"ip": ip, "ns_type": "udp", "port": port} for ip, port in servers],
            "groups": list(groups), "primary": not domains, "domains": list(domains) or None,
            "search_domains_enabled": search}
        return nid

    def add_user(self, uid, email, **fields):
        user = {"id": uid, "email": email, "name": uid, "role": "user", "auto_groups": ["g1"],
                "is_blocked": False, "is_service_user": False, "is_current": False,
                "idp_id": "authentik-1", "status": "active"}
        user.update(fields)
        self.users.append(user)
        return user

    def add_network(self, name, description=""):
        nid = self.new_id("n")
        self.networks[nid] = {"id": nid, "name": name, "description": description}
        return nid

    def add_resource(self, nid, name, address, groups=(), description="", enabled=True):
        rid = self.new_id("r")
        self.resources[rid] = {"id": rid, "net": nid, "name": name, "enabled": enabled,
                               "address": self.stored_address(address),
                               "description": description}
        self._set_resource_groups(rid, groups)
        return rid

    def add_router(self, nid, peer="", peer_groups=(), metric=9999, masquerade=True, enabled=True):
        rid = self.new_id("x")
        self.routers[rid] = {"id": rid, "net": nid, "peer": peer, "peer_groups": list(peer_groups),
                             "metric": metric, "masquerade": masquerade, "enabled": enabled}
        return rid

    def add_policy(self, name, rules, description="", enabled=True, checks=()):
        pid = self.new_id("pol")
        stored = []
        for i, rule in enumerate(rules):
            item = {"id": pid if i == 0 else "%s-%d" % (pid, i), "name": name, "enabled": True,
                    "description": "", "action": "accept", "bidirectional": False,
                    "protocol": "all", "sources": [], "destinations": []}
            item.update(rule)
            stored.append(item)
        self.policies[pid] = {"id": pid, "name": name, "description": description,
                              "enabled": enabled, "source_posture_checks": list(checks),
                              "rules": stored}
        return pid

    def fail(self, method, pattern, nth=1, status=500, body='{"message":"boom","code":500}',
             ctype="application/json", delay=0, headers=None):
        """The nth request that matches gets this answer instead of the real one."""
        self.failures.append({"method": method, "pattern": pattern, "left": nth, "status": status,
                              "body": body, "ctype": ctype, "delay": delay,
                              "headers": headers or {}})

    # --- questions for tests ---

    def writes(self):
        return [r for r in self.requests if r[0] != "GET"]

    def by_name(self, kind, name):
        return next((o for o in getattr(self, kind).values() if o["name"] == name), None)

    def names(self, kind):
        return sorted(o["name"] for o in getattr(self, kind).values())

    def resource_groups(self, rid):
        return [g["id"] for g in self.groups.values()
                if any(r["id"] == rid for r in g["resources"])]

    # --- behaviour of the panel ---

    @staticmethod
    def stored_address(address):
        try:
            if "/" in address:
                ipaddress.ip_interface(address)
                return address
            return str(ipaddress.ip_network(address))
        except ValueError:
            if not re.match(r"^(\*\.)?([a-z0-9_]([a-z0-9_-]*[a-z0-9])?\.)*[a-z0-9]([a-z0-9_-]*[a-z0-9])?$",
                            address.lower()):
                raise Reject(500, "internal server error")
            return address

    def _set_resource_groups(self, rid, group_ids):
        for gid in group_ids:
            if gid not in self.groups:
                raise Reject(404, "group: %s not found" % gid)
        for group in self.groups.values():
            group["resources"] = [r for r in group["resources"] if r["id"] != rid]
            if group["id"] in group_ids:
                group["resources"].append({"id": rid, "type": "host"})

    def _group_min(self, gid):
        return {"id": gid, "name": self.groups[gid]["name"]}

    def show_group(self, g):
        # The real panel sends null for empty lists here.
        return {"id": g["id"], "name": g["name"], "issued": g["issued"],
                "peers": [self.peers[p] for p in g["peers"]] or None,
                "resources": g["resources"] or None}

    def show_network(self, n):
        return dict(n, resources=[r["id"] for r in self.resources.values() if r["net"] == n["id"]] or None)

    def show_resource(self, r):
        out = {k: v for k, v in r.items() if k != "net"}
        out["type"] = "host"
        out["groups"] = [self._group_min(g) for g in self.resource_groups(r["id"])]
        return out

    @staticmethod
    def show_router(r):
        return {k: v for k, v in r.items() if k != "net"}

    def show_policy(self, p):
        out = copy.deepcopy(p)
        for rule in out["rules"]:
            for side in ("sources", "destinations"):
                rule[side] = [self._group_min(g) for g in rule[side]] or None
        return out

    def drop_resource(self, rid):
        self._set_resource_groups(rid, [])
        del self.resources[rid]

    def handle(self, method, path, body):
        parts = path.strip("/").split("/")
        if parts[0] != "api":
            raise Reject(404, "not found")
        kind, rest = parts[1], parts[2:]
        if kind == "networks" and len(rest) >= 2:
            return getattr(self, "do_" + rest[1])(method, rest[0], rest[2:], body)
        return getattr(self, "do_" + kind)(method, rest, body)

    def do_peers(self, method, rest, body):
        assert method == "GET", "peers are read only for the formula"
        return list(self.peers.values())

    def do_users(self, method, rest, body):
        if method == "PUT":
            user = next((u for u in self.users if u["id"] == urllib.parse.unquote(rest[0])), None)
            if not user:
                raise Reject(404, "user not found")
            if body.get("auto_groups") is None or "role" not in body:
                raise Reject(400, "auto_groups field can't be absent")
            if user["role"] == "owner" and body["is_blocked"]:
                raise Reject(403, "unable to block owner user")
            user.update(role=body["role"], auto_groups=body["auto_groups"],
                        is_blocked=body["is_blocked"])
            return user
        assert method == "GET", "users are only read or blocked by the formula"
        if rest == ["current"]:
            raise Reject(403, "permission denied")
        if rest:
            assert rest == ["svc%7C1", "tokens"], rest
            return self.tokens or None
        return self.users

    def do_accounts(self, method, rest, body):
        if method == "GET":
            return [{"id": "acc1", "settings": self.settings, "onboarding": {}}]
        assert method == "PUT" and rest == ["acc1"]
        new = body["settings"]
        result = {}
        for key, old in self.settings.items():
            if key in READ_ONLY_SETTINGS:
                result[key] = old
            elif key == "extra" and "extra" in new:
                result[key] = {k: new["extra"].get(k, zero(v)) for k, v in old.items()}
            elif key == "extra":
                result[key] = old
            else:
                result[key] = new.get(key, zero(old))
        self.settings = result
        return {"id": "acc1", "settings": result}

    def do_groups(self, method, rest, body):
        if method == "GET":
            return [self.show_group(g) for g in self.groups.values()]
        if method == "POST":
            if self.by_name("groups", body["name"]):
                raise Reject(409, "group with name %s already exists" % body["name"])
            gid = self.add_group(body["name"], peers=body.get("peers") or [],
                                 resources=body.get("resources") or [])
            return self.show_group(self.groups[gid])
        group = self.groups.get(rest[0])
        if not group:
            raise Reject(404, "group not found")
        if group["name"] == "All":
            raise Reject(422, "group ALL is not allowed")
        if method == "PUT":
            group.update(name=body["name"], peers=body.get("peers") or [],
                         resources=body.get("resources") or [])
            return self.show_group(group)
        gid = group["id"]
        linked = (group["resources"]
                  or any(gid in x["peer_groups"] for x in self.routers.values())
                  or any(gid in r["sources"] + r["destinations"]
                         for p in self.policies.values() for r in p["rules"])
                  or any(gid in n["groups"] for n in self.nameservers.values())
                  or any(gid in r["groups"] for r in self.routes.values()))
        if linked:
            raise Reject(400, "group has been linked")
        del self.groups[gid]
        return {}

    def do_networks(self, method, rest, body):
        if method == "GET":
            return [self.show_network(n) for n in self.networks.values()]
        if method == "POST":
            return self.networks[self.add_network(body["name"], body.get("description", ""))]
        network = self.networks.get(rest[0])
        if not network:
            raise Reject(404, "network not found")
        if method == "PUT":
            network.update(name=body["name"], description=body.get("description", ""))
            return network
        for rid in [r["id"] for r in self.resources.values() if r["net"] == network["id"]]:
            self.drop_resource(rid)
        for xid in [x["id"] for x in self.routers.values() if x["net"] == network["id"]]:
            del self.routers[xid]
        del self.networks[network["id"]]
        return {}

    def do_resources(self, method, nid, rest, body):
        if nid not in self.networks:
            raise Reject(404, "network not found")
        if method == "GET":
            return [self.show_resource(r) for r in self.resources.values() if r["net"] == nid] or None
        if method == "DELETE":
            self.drop_resource(rest[0])
            return {}
        for key in ("name", "address", "enabled", "groups"):
            assert key in body, key
        twin = self.by_name("resources", body["name"])
        if twin and (method == "POST" or twin["id"] != rest[0]):
            raise Reject(422, "resource with name %s already exists" % body["name"])
        if method == "POST":
            rid = self.add_resource(nid, body["name"], body["address"], body["groups"],
                                    body.get("description", ""), body["enabled"])
        else:
            rid = rest[0]
            self.resources[rid].update(name=body["name"], enabled=body["enabled"],
                                       address=self.stored_address(body["address"]),
                                       description=body.get("description", ""))
            self._set_resource_groups(rid, body["groups"])
        return self.show_resource(self.resources[rid])

    def do_routers(self, method, nid, rest, body):
        if method == "GET":
            return [self.show_router(x) for x in self.routers.values() if x["net"] == nid]
        if method == "DELETE":
            del self.routers[rest[0]]
            return {}
        peer, groups = body.get("peer") or "", body.get("peer_groups") or []
        if bool(peer) == bool(groups):
            raise Reject(500, "internal server error")
        values = {"peer": peer, "peer_groups": groups, "metric": body["metric"],
                  "masquerade": body["masquerade"], "enabled": body["enabled"]}
        xid = self.add_router(nid, **values) if method == "POST" else rest[0]
        self.routers[xid].update(values)
        return self.show_router(self.routers[xid])

    def do_policies(self, method, rest, body):
        if method == "GET":
            return [self.show_policy(p) for p in self.policies.values()]
        if method == "DELETE":
            del self.policies[rest[0]]
            return {}
        if not body["rules"]:
            raise Reject(422, "policy rules shouldn't be empty")
        pid = rest[0] if rest else self.new_id("pol")
        rules = []
        for rule in body["rules"]:
            rule = copy.deepcopy(rule)
            for side, res in (("sources", "sourceResource"), ("destinations", "destinationResource")):
                if (side in rule) == (res in rule):
                    raise Reject(422, "specify either %s or %s" % (side, res))
                rule[side] = [g for g in rule.get(side, []) if g in self.groups]
            if rule.get("ports") and rule.get("port_ranges"):
                raise Reject(422, "specify either individual ports or port ranges, not both")
            rule.setdefault("id", pid)
            rule.setdefault("description", "")
            rules.append(rule)
        if len({r["id"] for r in rules}) != len(rules):
            raise Reject(500, "failed to create policy in store")
        self.policies[pid] = {"id": pid, "name": body["name"], "enabled": body["enabled"],
                              "description": body.get("description", ""), "rules": rules,
                              "source_posture_checks": body.get("source_posture_checks") or []}
        return self.show_policy(self.policies[pid])

    def do_dns(self, method, rest, body):
        assert rest[0] == "nameservers", "other DNS objects are not touched by the formula"
        if method == "GET":
            return list(self.nameservers.values())
        if method == "DELETE":
            del self.nameservers[rest[1]]
            return {}
        assert set(body) == {"name", "description", "nameservers", "enabled", "groups", "primary",
                             "domains", "search_domains_enabled"}, body
        own = rest[1] if len(rest) > 1 else None
        if not 1 <= len(body["name"]) <= 40:
            raise Reject(422, "nameserver group name should be between 1 and 40")
        if any(n["name"] == body["name"] and n["id"] != own for n in self.nameservers.values()):
            raise Reject(422, "nameserver group with name %s already exist" % body["name"])
        if body["primary"] == bool(body["domains"]) or (
                body["primary"] and body["search_domains_enabled"]):
            raise Reject(422, "nameserver group primary status is wrong")
        if any(d.startswith("*.") for d in body["domains"]):
            raise Reject(422, "wildcards not allowed")
        if not 1 <= len(body["nameservers"]) <= 3:
            raise Reject(422, "the list of nameservers should be 1 or 3")
        if not body["groups"] or any(g not in self.groups for g in body["groups"]):
            raise Reject(422, "group id not found")
        assert all(set(s) == {"ip", "port", "ns_type"} and s["ns_type"] == "udp"
                   for s in body["nameservers"])
        nid = own or self.new_id("ns")
        self.nameservers[nid] = dict(body, id=nid)
        return self.nameservers[nid]

    def do_routes(self, method, rest, body):
        if method == "GET":
            return list(self.routes.values())
        if method == "DELETE":
            del self.routes[rest[0]]
            return {}
        for key in ("network_id", "description", "enabled", "metric", "masquerade", "groups",
                    "keep_route", "network"):
            assert key in body, key
        assert "domains" not in body and "peer_groups" not in body
        own = rest[0] if rest else None
        if not 1 <= len(body["network_id"]) <= 40:
            raise Reject(422, "identifier should be between 1 and 40 characters")
        if body["peer"] not in self.peers:
            raise Reject(422, "peer with ID %s not found" % body["peer"])
        if not body["groups"] or any(g not in self.groups for g in body["groups"]):
            raise Reject(422, "group id not found")
        fields = {k: v for k, v in body.items() if k not in ("network_id", "peer", "groups")}
        fields.setdefault("skip_auto_apply", False)
        rid = self.add_route(body["network_id"], body["peer"], body["groups"], **fields)
        if own:
            self.routes[own] = dict(self.routes.pop(rid), id=own)
        return self.routes[own or rid]

    # --- HTTP ---

    def __enter__(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, status, body, ctype="application/json", headers=None):
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)

            def serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                body = json.loads(raw) if raw else None
                fake.requests.append((self.command, self.path, body))
                for failure in fake.failures:
                    if failure["method"] == self.command and re.search(failure["pattern"], self.path):
                        failure["left"] -= 1
                        if failure["left"] == 0:
                            time.sleep(failure["delay"])
                            try:
                                self.send(failure["status"], failure["body"], failure["ctype"],
                                          failure["headers"])
                            except OSError:
                                pass  # the client has given up, that is the test
                            return
                if self.path == "/api/instance":  # needs no token
                    fake.instance_failures -= 1
                    up = fake.instance_failures < 0
                    self.send(200 if up else 502, '{"setup_required":false}')
                    return
                if self.headers.get("Authorization") != "Token " + TOKEN:
                    self.send(401, '{"message":"token invalid","code":401}')
                    return
                try:
                    self.send(200, json.dumps(fake.handle(self.command, self.path, body)))
                except Reject as err:
                    self.send(err.status, json.dumps({"message": err.message, "code": err.status}))

            do_GET = do_POST = do_PUT = do_DELETE = serve

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01},
                         daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
