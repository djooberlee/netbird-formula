# States

Nothing is applied by `netbird` alone. Choose the states that a host needs.

## Order of the states

On a new installation: `netbird.server`, then by hand the first administrator and the API token, then
`netbird.panel`, then by hand the setup key, then `netbird.gateway`. The optional
`netbird.user_sync_authentik` comes last. The [quickstart](quickstart.md) has every step.

Later the states do not depend on each other and can run in any order.

## `netbird.server`

**What it does.** Runs the panel as a Docker Compose project: Traefik with a certificate from Let's
Encrypt, the dashboard, and `netbird-server` (management, signal, relay, STUN).

**Changes on the host.**

| Object | Note |
|---|---|
| `<dir>/docker-compose.yml`, `<dir>/dashboard.env` | mode 644 |
| `<dir>/config.yaml` | mode 600, holds the three secrets |
| containers `netbird-traefik`, `netbird-dashboard`, `netbird-server` | created anew only after a change of a file, started if one is stopped |

Docker creates the volumes `<compose_project>_netbird_data` and
`<compose_project>_netbird_traefik_letsencrypt`. The formula never deletes a volume.

**Changes in the panel.** None. A change of `config.yaml` or of the server image restarts
`netbird-server`: the panel is away for some seconds. Established direct tunnels stay.

**With `test=true`.** Shows the differences of the files. The difference of `config.yaml` is not shown,
because it holds secrets: you only see that it would change. No container is touched.

**Depends on.** Docker with the Compose plugin, the DNS name, open ports 80, 443 and 3478/udp.

## `netbird.panel`

**What it does.** Compares the pillar with the panel and makes the panel match. It reads everything
first, checks the limits, and only then changes the first object. If something is wrong before that, it
changes nothing.

**Changes on the host.** `<dir>/panel/` (mode 700) with the script `netbird_apply.py`, the API token
(mode 600) and `desired.json` (mode 600). The last one is the pillar without the token. It is there for
the difference in the output and for runs by hand.

**Changes in the panel.** Creates, changes and deletes groups, networks, routers, resources, policies,
name server entries, exit nodes and account settings. Order: groups, networks, routers, resources, policies, name servers,
exit nodes, settings; deletions in
reverse order.

**With `test=true`.** Sends only `GET` requests and lists what would be created, changed and deleted, at
most 10 names for each kind. A refusal, for example by the deletion limit, also fails the test run.
Two traps:

- on the first run nothing is compared, because the script is not on the host yet;
- the plan uses the script and the token that are on the host. A new token from the pillar is used only
  after an apply, see
  [troubleshooting](troubleshooting.md#a-test-run-still-uses-the-old-script-or-token).

**Depends on.** A running panel, an API token of an administrator, and the key `netbird:server:dir`.

### What the formula owns

| Object | Belongs to the formula if |
|---|---|
| network, resource, policy | its description ends with the marker, by default `Managed by Salt` |
| router | its network belongs to the formula |
| group | never: the API has no description for groups. A group is created if it is missing and deleted only through `absent` |
| account setting | it is listed under `settings` |

- Everything else is left alone: devices, users, setup keys, DNS settings, posture checks, identity
  providers.
- An object of the same name without the marker stops the run. `adopt: true` takes it over.
- `absent` deletes an object by name, also one without the marker.

## `netbird.gateway`

**What it does.** Installs the NetBird client from the package repository of NetBird, registers it once and
keeps its settings.

**Changes on the host.**

| Object | Note |
|---|---|
| `/usr/share/keyrings/netbird-archive-keyring.gpg`, `/etc/apt/sources.list.d/netbird.list` | the key is part of the formula |
| package `netbird` | fixed version, held |
| service `netbird` | enabled and running |
| `net.ipv4.ip_forward` = 1 | also in the sysctl configuration |
| `/usr/local/lib/netbird-formula/` | the script; the setup key is there only during a registration |

NetBird itself creates the interface `wt0` and firewall rules, see
[security](security.md#netbird-rules-on-a-gateway-come-before-ufw).

**Changes in the panel.** A registration creates one peer, in the groups of the setup key.

**With `test=true`.** Says whether the client would be registered, which setting would change from which
value, or that nothing is to do. On the first run it only says that the client will be installed.

**Depends on.** The panel must answer. The host needs UDP 51820 open and access to `pkgs.netbird.io`.

Never done by this state: `netbird deregister`, deleting `/var/lib/netbird`, moving a client to another
panel.

## `netbird.user_sync_authentik`

**Optional. This is the only state that needs Authentik.** The panel works with local users, or with any
OpenID Connect provider that you connect by hand. The script speaks only the API of Authentik and does not
work with another provider. Without Authentik do not apply this state; nothing else depends on it.

**What it does.** NetBird asks the identity provider again only when a session expires, by default after 24
hours. This state installs a timer that looks every minute and blocks a NetBird user whose account in
Authentik with the same e-mail does not exist, is deactivated, or is in none of `allowed_groups`.

- Never blocked: the owner, local users, service users.
- Nobody is ever unblocked. Do it in the dashboard.

**Changes on the host.** `<dir>/user_sync_authentik/` (mode 700) with the script and the file `env` (mode
600) with two tokens; the units `netbird-user-sync-authentik.service` and
`netbird-user-sync-authentik.timer`.

The state was called `netbird.user_sync` before. On a host that still has the old one it removes, after the
new timer runs, the units `netbird-user-sync.service` and `netbird-user-sync.timer` and the directory
`<dir>/user_sync` with everything in it. Rename the key in your pillar from `netbird:user_sync` to
`netbird:user_sync_authentik` first.

**Changes in the panel.** The state itself changes nothing. The timer sets users to blocked.

**With `test=true`.** Shows the files that would change. The script is not run. To see whom it would block,
run it on the host without `--apply`:

```bash
cd /root/netbird/user_sync_authentik && (set -a; . ./env; set +a; python3 netbird_user_sync_authentik.py)
```

No output means: nobody.

**Depends on.** The panel, Authentik, and the key `netbird:server:dir`.

## What no state does

- Install Docker, set DNS records, open ports.
- Create users, setup keys or API tokens.
- Configure the identity provider or its connection in the panel.
- Back up the database, watch anything, renew a token.
- Run itself on a schedule.
- Configure client devices.
