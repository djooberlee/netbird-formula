#!/usr/bin/env python3
"""Register the NetBird client of this host as a gateway and keep its settings.

  netbird_gateway.py plan        only says what would happen
  netbird_gateway.py apply       registers, changes settings or does nothing
  netbird_gateway.py registered  exit code 1 only when a registration with the setup key is needed

stdout: one JSON object for Salt `cmd.run` with `stateful`. Exit code 1: failed.

`netbird up` on a connected client ignores new flags and exits with 0, so a setting is changed
by `down` and `up`, and the result is always checked (REQ-W-3, 5, 9 in docs/internals/SPEC.md).
Standard library only, Python 3.8 or newer.
"""
import argparse
import ipaddress
import json
import os
import signal
import subprocess
import sys
import time
import urllib.parse

CONFIG = "/var/lib/netbird/default.json"
PROFILE = "default"
CLOUD = "https://api.netbird.io:443"    # in the configuration of a fresh package
COMMAND_LIMIT = 60
STATUS_WAIT = 60
DOWN_WAIT = 180      # a client with hundreds of resources needs more than a minute to stop
POLL = 1
NOT_REGISTERED = ("NeedsLogin", "LoginFailed", "SessionExpired")
CONFIG_KEYS = (("wireguard_port", "WgPort", int), ("disable_dns", "DisableDNS", bool),
               ("disable_client_routes", "DisableClientRoutes", bool))


class GatewayError(Exception):
    def __init__(self, message, changed=False):
        super().__init__(message)
        self.changed = changed


class NotInstalled(GatewayError):
    pass


def normal_url(text):
    """scheme://host:port, as the client stores it."""
    try:
        parts = urllib.parse.urlsplit(text)
        port = parts.port or {"https": 443, "http": 80}[parts.scheme]
        if not parts.hostname:
            raise ValueError
    except (ValueError, KeyError):
        raise GatewayError("%r is not a valid management URL" % text)
    return "%s://%s:%d" % (parts.scheme, parts.hostname, port)


def netbird(*arguments):
    """Run the client. Returns (exit code, stdout, all output in one line)."""
    try:
        done = subprocess.run(("netbird",) + arguments, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=COMMAND_LIMIT)
    except FileNotFoundError:
        raise NotInstalled("the netbird client is not installed")
    except subprocess.TimeoutExpired:
        return 1, "", "netbird %s did not finish in %g seconds" % (arguments[0], COMMAND_LIMIT)
    return done.returncode, done.stdout, " ".join((done.stderr + " " + done.stdout).split())[:500]


def read_status():
    """The state of the client as it calls it, or a description of why there is none."""
    code, out, text = netbird("status", "--json")
    try:
        data = json.loads(out)
        profile = data.get("profileName", PROFILE)
        status = data["daemonStatus"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, "the client does not answer: %s" % text
    if profile != PROFILE:
        raise GatewayError("the client uses the profile %r, only %r is supported"
                           % (profile, PROFILE))
    return status, status


def wait_for(wanted=None, limit=None):
    """Wait for the wanted state, or for any state that is not a transition."""
    end = time.monotonic() + (limit or STATUS_WAIT)
    while True:
        status, text = read_status()
        if status == wanted or (wanted is None and status not in (None, "Connecting")):
            return status, text
        if time.monotonic() > end:
            return status, text
        time.sleep(POLL)


def read_config():
    try:
        with open(CONFIG, encoding="utf-8") as handle:
            data = json.load(handle)
        found = {name: data[key] for name, key, _ in CONFIG_KEYS}
        if not all(type(found[name]) is kind for name, _, kind in CONFIG_KEYS):
            raise TypeError
        found["url"] = normal_url("%s://%s" % (data["ManagementURL"]["Scheme"],
                                               data["ManagementURL"]["Host"]))
        found["identity"] = data["PrivateKey"]
        found["dns_resolver_address"] = data.get("CustomDNSAddress") or None
    except (OSError, ValueError, KeyError, TypeError, GatewayError) as err:
        raise GatewayError("cannot read %s (%s)" % (CONFIG, type(err).__name__))
    return found


def differences(config, wanted):
    names = [name for name, _, _ in CONFIG_KEYS]
    if wanted["dns_resolver_address"]:  # REQ-W-10: without the key it is left alone
        names.append("dns_resolver_address")
    return ["%s: %s -> %s" % (name, "(none)" if config[name] is None else config[name], wanted[name])
            for name in names if config[name] != wanted[name]]


def decide(wanted):
    """Return (action, why, configuration); action is None, register, change or connect."""
    status, text = wait_for()
    config = read_config()
    if config["url"] != wanted["url"] and not (config["url"] == CLOUD and status in NOT_REGISTERED):
        raise GatewayError("the client belongs to %s, not to %s (state: %s); it is not registered "
                           "again automatically" % (config["url"], wanted["url"], text))
    if status in NOT_REGISTERED:
        return "register", "register with %s" % wanted["url"], config
    different = ", ".join(differences(config, wanted))
    if status == "Idle":
        return "connect", "connect the stopped client" + (", " + different if different else ""), config
    if status != "Connected":
        raise GatewayError("the client has no clear state after %g seconds: %s" % (STATUS_WAIT, text))
    if different:
        return "change", "change " + different, config
    return None, "the client is registered with %s and has the wanted settings" % wanted["url"], config


def up_arguments(wanted, key_file=None):
    out = ["up", "--management-url", wanted["url"],
           "--wireguard-port", str(wanted["wireguard_port"]),
           "--disable-dns=%s" % str(wanted["disable_dns"]).lower(),
           "--disable-client-routes=%s" % str(wanted["disable_client_routes"]).lower()]
    if wanted["dns_resolver_address"]:
        out += ["--dns-resolver-address", wanted["dns_resolver_address"]]
    return out + (["--setup-key-file", key_file] if key_file else [])


def resolver_address(text):
    """REQ-W-10"""
    host, _, port = text.rpartition(":")
    try:
        if str(ipaddress.IPv4Address(host)) == "127.0.0.1" or not 1 <= int(port) <= 65535:
            raise ValueError
    except ValueError:
        raise GatewayError("dns_resolver_address %r is not valid; write for example "
                           "127.0.0.153:5053, not 127.0.0.1" % text)
    return text


def check(wanted, before):
    """REQ-W-9: what `netbird up` says proves nothing."""
    status, text = wait_for("Connected")
    after = read_config()
    problems = [] if status == "Connected" else ["the client is not connected: %s" % text]
    if after["url"] != wanted["url"]:
        problems.append("the management URL is %s" % after["url"])
    problems += ["not applied: %s" % x for x in differences(after, wanted)]
    if after["identity"] != before["identity"]:
        problems.append("the identity of the client has changed")
    if problems:
        raise GatewayError("netbird up ended, but " + "; ".join(problems), changed=True)


def apply(action, wanted, before, key_file):
    if action == "register":
        try:
            with open(key_file, encoding="utf-8") as handle:
                present = bool(handle.read().strip())
        except OSError:
            present = False
        if not present:
            raise GatewayError("there is no setup key in %s" % key_file)
        code, _, text = netbird(*up_arguments(wanted, key_file))
        if code:
            raise GatewayError("the registration failed: %s" % text)
    else:
        if action == "change":
            code, _, text = netbird("down")
            if code and wait_for("Idle", DOWN_WAIT)[0] != "Idle":
                raise GatewayError("the client did not stop, it may be NOT CONNECTED; netbird down "
                                   "failed: %s" % text, changed=True)
        code, _, text = netbird(*up_arguments(wanted))
        if code:    # the gateway is down now, so try once more
            code, _, text = netbird(*up_arguments(wanted))
        if code:
            raise GatewayError("the gateway is NOT CONNECTED, netbird up failed twice: %s. "
                               "Run on the host: netbird up" % text, changed=True)
    check(wanted, before)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise GatewayError("wrong arguments: %s" % message)


def parse(argv):
    parser = Parser(description="Register the NetBird client and keep its settings.")
    parser.add_argument("mode", choices=("plan", "apply", "registered"))
    parser.add_argument("--management-url", required=True)
    parser.add_argument("--wireguard-port", required=True, type=int)
    parser.add_argument("--disable-dns", action="store_true")
    parser.add_argument("--disable-client-routes", action="store_true")
    parser.add_argument("--dns-resolver-address")
    parser.add_argument("--setup-key-file", required=True)
    args = parser.parse_args(argv)
    if not 1 <= args.wireguard_port <= 65535:
        raise GatewayError("the port %d is not valid" % args.wireguard_port)
    return args, {"url": normal_url(args.management_url), "wireguard_port": args.wireguard_port,
                  "disable_dns": args.disable_dns,
                  "disable_client_routes": args.disable_client_routes,
                  "dns_resolver_address": None if args.dns_resolver_address is None
                  else resolver_address(args.dns_resolver_address)}


def secret_of(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    except (OSError, ValueError):
        return ""


def finish(code, changed, comment, secret=""):
    print(json.dumps({"changed": changed,
                      "comment": comment.replace(secret, "***") if secret else comment}))
    return code


def main(argv):
    secret = ""
    try:
        args, wanted = parse(argv)
        if args.mode == "registered":
            try:
                return 1 if decide(wanted)[0] == "register" else 0
            except NotInstalled:
                return 1
            except GatewayError:    # `apply` reports it; the key would not help
                return 0
        secret = secret_of(args.setup_key_file)
        if args.mode == "plan":
            try:
                action, why, _ = decide(wanted)
            except NotInstalled:
                return finish(0, True, "the client will be installed and registered")
            return finish(0, bool(action), ("would " if action else "") + why, secret)

        # Salt may reach this host through this very gateway: losing SSH between down and up must
        # not stop the script (REQ-W-5).
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        try:
            action, why, before = decide(wanted)
            if action:
                apply(action, wanted, before, args.setup_key_file)
            return finish(0, bool(action), ("done: " if action else "") + why, secret)
        finally:
            if os.path.exists(args.setup_key_file):
                os.unlink(args.setup_key_file)
    except GatewayError as err:
        return finish(1, err.changed, str(err), secret)
    except Exception as err:
        return finish(1, False, "unexpected %s: %s" % (type(err).__name__, err), secret)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
