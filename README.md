# netbird-formula

A Salt formula for a self-hosted [NetBird](https://netbird.io) VPN. The pillar describes the panel,
the gateways, the access rules and the list of servers. Salt makes the installation match it.

## States

| State | Host | What it manages |
|---|---|---|
| `netbird.server` | panel | the panel: Docker Compose with Traefik, dashboard and the combined NetBird server |
| `netbird.panel` | panel | groups, networks, resources, routers, policies, DNS servers for clients, exit nodes and account settings, through the REST API |
| `netbird.gateway` | gateways | the NetBird client as a gateway |
| `netbird.user_sync_authentik` | panel | optional, only with Authentik: a timer that blocks NetBird users who lost access there |

All states can run again at any time and support `test=true`.

**Authentik is needed only by `netbird.user_sync_authentik`.** The panel works with its own local users, or
with any OpenID Connect provider that you connect by hand in the dashboard. The script of that state does
not work with other providers.

## Requirements

- Salt 3006. Tried with `salt-ssh`; `salt-minion` should work too, but was not tried.
- Panel host: Docker with the Compose plugin, Python 3.8 or newer, a DNS name.
- Gateways: Debian or Ubuntu with `apt`, systemd, Python 3.8 or newer.
- A place for secrets that your pillar can read.

The formula does not install Docker and does not manage DNS, firewalls, client devices or the
identity provider.

## Status

Used on one test installation with NetBird 0.85.1: one panel, one gateway, about 1400 resources.
Not used in production yet. There is no backup, no monitoring and no renewal of tokens in the
formula, see [operations](docs/operations.md). No licence has been chosen yet.

## Documents

| Document | For |
|---|---|
| [docs/quickstart.md](docs/quickstart.md) | from an empty server to the first connected client |
| [docs/pillar.md](docs/pillar.md) | every pillar key |
| [docs/states.md](docs/states.md) | what each state does and changes |
| [docs/topologies.md](docs/topologies.md) | where to put panel and gateways, exit nodes, DNS for clients |
| [docs/operations.md](docs/operations.md) | daily work, upgrades, backup, adopting an existing installation |
| [docs/security.md](docs/security.md) | tokens, secrets, what is open |
| [docs/troubleshooting.md](docs/troubleshooting.md) | every error message and common problems |
| [docs/development.md](docs/development.md) | how to change the formula |
| [docs/internals/](docs/internals/SPEC.md) | specification, design, test plan |
| [pillar.example](pillar.example) | a complete pillar |
