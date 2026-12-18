# netbird-formula

Salt formula for a self-hosted [NetBird](https://netbird.io) VPN, everything described in pillar:

| State | What it manages |
|---|---|
| `netbird.server` | the panel: Docker Compose with Traefik, dashboard and the combined NetBird server |
| `netbird.panel` | groups, networks, resources, routers, policies and account settings, through the REST API |
| `netbird.user_sync` | a timer that blocks NetBird users who were deactivated or lost their group in Authentik |
| `netbird.gateway` | the NetBird client as a routing peer |

**Status: work in progress.** The specification and the script behind `netbird.panel`
(`netbird/files/netbird_apply.py`) are written and tested against a fake panel only. The Salt
states are not written. Nothing here is usable yet.

- Specification: [docs/SPEC.md](docs/SPEC.md)
- Design: [docs/DESIGN.md](docs/DESIGN.md)
- Acceptance criteria and test plan: [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)
- Rules for contributors and coding agents: [AGENTS.md](AGENTS.md)

Idempotent, works with `test=true` and through `salt-ssh`. Where Salt has no good native state
(API objects), a small script with `plan` and `apply` modes is run by `cmd.run` with `stateful`.
