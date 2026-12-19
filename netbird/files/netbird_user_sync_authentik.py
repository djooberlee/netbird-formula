#!/usr/bin/env python3
"""Block NetBird users who lost access in Authentik.

A NetBird user is blocked when the Authentik account with the same email does not exist, is
deactivated, or is in none of the allowed groups. Nobody is ever unblocked. Owner, local and
service users are skipped. Without --apply it only prints what it would do.

It changes nothing when the answer of Authentik looks wrong or when too many users would be
blocked at once, so that a failure of Authentik cannot lock everybody out.

Environment:
  NETBIRD_URL, NETBIRD_TOKEN      access token of a service user with the role admin
  AUTHENTIK_URL, AUTHENTIK_TOKEN  token of a user who may only view users and groups
  ALLOWED_GROUPS                  JSON list of group names
  MAX_BLOCK                       the most users to block in one run

Exit code 1: refused, failed, or some user could not be blocked.
Standard library only, Python 3.8 or newer. The requirements (REQ-U-*) are in docs/internals/SPEC.md.
"""
import argparse
import http.client
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 20
PAGE_SIZE = 100


class SyncError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


def call(base, authorization, path, method="GET", body=None):
    what = "%s %s" % (method, path.split("?")[0])
    request = urllib.request.Request(
        base.rstrip("/") + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": authorization, "Content-Type": "application/json",
                 "Accept": "application/json", "User-Agent": "netbird-formula"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as answer:
            return json.loads(answer.read().decode())
    except urllib.error.HTTPError as err:
        raise SyncError("%s: status %d%s" % (what, err.code, reason_of(err, authorization)))
    except (OSError, http.client.HTTPException) as err:
        raise SyncError("%s: no answer (%s)" % (what, getattr(err, "reason", None) or err))
    except ValueError:
        raise SyncError("%s: the answer is not JSON" % what)


def reason_of(err, authorization):
    try:
        message = str(json.loads(err.read().decode())["message"])
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return ""
    # First hide the token, then cut: half a token must not get through.
    return ", " + " ".join(message.replace(authorization.split(" ", 1)[1], "***").split())[:300]


def settings(env):
    """REQ-U-13"""
    out = {}
    for key in ("NETBIRD_URL", "NETBIRD_TOKEN", "AUTHENTIK_URL", "AUTHENTIK_TOKEN",
                "ALLOWED_GROUPS", "MAX_BLOCK"):
        out[key] = env.get(key, "").strip()
        if not out[key]:
            raise SyncError("%s is not set" % key)
    try:
        groups = json.loads(out["ALLOWED_GROUPS"])
    except ValueError:
        groups = None
    if not isinstance(groups, list) or not groups or not all(
            isinstance(g, str) and g for g in groups):
        raise SyncError("ALLOWED_GROUPS is not a JSON list of group names")
    if not out["MAX_BLOCK"].isdigit():
        raise SyncError("MAX_BLOCK is not a number")
    return dict(out, ALLOWED_GROUPS=set(groups), MAX_BLOCK=int(out["MAX_BLOCK"]))


def normal(email):
    return (email or "").strip().lower()


def authentik_accounts(url, token, allowed):
    """email -> list of (active, in an allowed group). REQ-U-4: stops on anything unexpected."""
    accounts, page = {}, 1
    while page:
        query = urllib.parse.urlencode({"page": page, "page_size": PAGE_SIZE,
                                        "include_groups": "true"})
        data = call(url, "Bearer " + token, "/api/v3/core/users/?" + query)
        try:
            for user in data["results"]:
                names = {g["name"] for g in user["groups_obj"]}
                if not isinstance(user["is_active"], bool):
                    raise TypeError
                accounts.setdefault(normal(user["email"]), []).append(
                    (user["is_active"], bool(names & allowed)))
            following = data["pagination"]["next"]
        except (KeyError, TypeError, AttributeError):
            raise SyncError("Authentik sent an unexpected answer")
        if following and (not isinstance(following, (int, float)) or following <= page):
            raise SyncError("Authentik sent an unexpected next page")
        page = int(following or 0)
    everyone = [a for same in accounts.values() for a in same]
    if not any(active for active, _ in everyone):
        raise SyncError("Authentik returned no active users")
    if not any(active and member for active, member in everyone):
        raise SyncError("no active Authentik user is in any of the allowed groups (%s), "
                        "was a group renamed?" % ", ".join(sorted(allowed)))
    return accounts


def why_blocked(accounts):
    """The reason to block, or None while one account still gives access (REQ-U-1, 7)."""
    if not accounts:
        return "not found in Authentik"
    if not any(active for active, _ in accounts):
        return "deactivated in Authentik"
    if not any(active and member for active, member in accounts):
        return "not in any allowed group"
    return None


def netbird_users(url, token):
    users = call(url, "Token " + token, "/api/users")
    if not isinstance(users, list):
        raise SyncError("NetBird sent an unexpected answer")
    for user in users:
        if (not isinstance(user, dict) or not isinstance(user.get("is_blocked"), bool)
                or not all(isinstance(user.get(k), str) for k in ("id", "email", "role"))):
            raise SyncError("NetBird sent an unexpected user")
    return users


def sync(config, apply):
    accounts = authentik_accounts(config["AUTHENTIK_URL"], config["AUTHENTIK_TOKEN"],
                                  config["ALLOWED_GROUPS"])
    to_block = []
    for user in netbird_users(config["NETBIRD_URL"], config["NETBIRD_TOKEN"]):
        if (user.get("is_service_user") or user["is_blocked"] or user["role"] == "owner"
                or user.get("idp_id") == "local"):
            continue
        if not normal(user["email"]):
            print("skipped, no email: %s" % user["id"])
            continue
        why = why_blocked(accounts.get(normal(user["email"])))
        if why:
            to_block.append((user, why))
    if len(to_block) > config["MAX_BLOCK"]:
        raise SyncError("%d users would be blocked, MAX_BLOCK is %d: %s" % (
            len(to_block), config["MAX_BLOCK"], ", ".join(u["email"] for u, _ in to_block)))

    failed = False
    for user, why in to_block:
        if apply:
            try:
                call(config["NETBIRD_URL"], "Token " + config["NETBIRD_TOKEN"],
                     "/api/users/" + urllib.parse.quote(user["id"], safe=""), "PUT",
                     {"role": user["role"], "auto_groups": user.get("auto_groups") or [],
                      "is_blocked": True})
            except SyncError as err:  # REQ-U-11
                failed = True
                print("ERROR, not blocked: %s (%s): %s" % (user["email"], why, err),
                      file=sys.stderr)
                continue
        print("%s: %s (%s)" % ("blocked" if apply else "would block", user["email"], why))
    return 1 if failed else 0


def main(argv, env):
    parser = argparse.ArgumentParser(description="Block NetBird users who lost access in Authentik.")
    parser.add_argument("--apply", action="store_true", help="block; without it only print")
    args = parser.parse_args(argv)
    try:
        return sync(settings(env), args.apply)
    except SyncError as err:  # one line for the journal
        print("ERROR, nothing was changed: %s" % err, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
