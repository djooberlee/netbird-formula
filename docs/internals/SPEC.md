# netbird-formula: specification

Status: draft 2 (assumptions checked against NetBird 0.85.1 and Salt 3006, see ACCEPTANCE §1).
Change rule: when behaviour changes, change this file and the test first, then the code.

Related: [DESIGN.md](DESIGN.md) (how), [ACCEPTANCE.md](ACCEPTANCE.md) (how we know it works).

## 1. Purpose

A Salt formula that describes a self-hosted NetBird installation completely as code:
the panel server, the gateways (routing peers), the objects inside the panel (groups,
networks, resources, policies, account settings) and the job that blocks users who lost
access in Authentik.

NetBird is being evaluated as a replacement for OpenVPN. Today the route list of OpenVPN is
built from Salt pillar and refreshed by a daily `state.apply openvpn`. The formula must give
NetBird the same property: a server added to the pillar appears in NetBird after the next
daily run, with no manual step.

The formula has no knowledge of a particular installation: every instance (a panel and its
gateways) is described only by its pillar, so test and production differ only in pillar.

## 2. Scope

In scope:

| Component | State | Target host |
|---|---|---|
| Panel server (Docker Compose: Traefik, dashboard, netbird-server) | `netbird.server` | panel |
| Objects in the panel through its REST API | `netbird.panel` | panel |
| Blocking of users removed in Authentik | `netbird.user_sync_authentik` | panel |
| Gateway: NetBird client as a routing peer | `netbird.gateway` | gateways |

Out of scope (do not build, do not "improve"):

- Clients on user devices (Windows, macOS, phones).
- The identity provider side (application, groups, service account for the user sync).
- DNS records, firewall rules and the installation of Docker: use the states you already
  have for them. The formula only documents what it needs (§9).
- Migration of OpenVPN users, removal of OpenVPN.
- Enterprise features of NetBird (SCIM and the other `/api/integrations/*` endpoints).

## 3. Terms

Use the words of NetBird itself, in pillar, code and messages.

| Term | Meaning |
|---|---|
| panel | the NetBird management server with its dashboard and REST API |
| peer | a device registered in the panel (a user device or a gateway) |
| gateway, routing peer | a peer that forwards traffic of other peers to resources |
| group | a named set of peers and/or resources; policies refer to groups |
| network | a container of resources plus the routers that reach them |
| resource | one destination inside a network: host IP, subnet (CIDR) or domain |
| router | the link "this peer (or peer group) routes this network" |
| policy | a rule "source groups may reach destination groups" |
| setup key | a secret used by a gateway to register without a browser login |
| desired state | what the pillar says must exist |
| managed object | an object created by this formula, recognised by the marker (§6.3) |

## 4. General requirements

- **REQ-G-1** Every state is idempotent: a second run right after a successful run reports no
  changes and changes nothing.
- **REQ-G-2** Every state supports `test=true`: it reports what would change and changes
  nothing, on the host and in the panel.
- **REQ-G-3** No host name, domain, IP address or secret is written in the formula. Everything
  comes from pillar. Defaults may exist only for values that are the same everywhere.
- **REQ-G-4** Secrets reach the formula only through pillar (from a secret store such as Vault;
  the formula does not care how). Secrets are never placed on a command line, never
  printed to stdout or stderr, never written to a file readable by others than root (mode 600).
- **REQ-G-5** Scripts shipped by the formula use only the Python standard library and run on
  Python 3.8 (Ubuntu 20.04) and newer.
- **REQ-G-6** Things that a native Salt state does well (files, packages, services, timers,
  sysctl) use the native state. `cmd.run` with `stateful` is used only where no good native
  state exists (API objects, gateway registration, `docker compose up`).
- **REQ-G-7** A state must work through `salt-ssh` and must not need custom modules synced to the host.
- **REQ-G-8** Applying the formula to a host that was set up by hand must adopt it: no
  reinstall, no new database, no new peer identity (see §5.4, §8.3).
- **REQ-G-9** Messages, comments, code and commit messages are in English.
- **REQ-G-10** The documents for users match the code. `docs/pillar.md` describes every pillar key
  that the formula reads or the validator accepts, and no other, with the right default and the
  right "required". `docs/troubleshooting.md` holds every message of the scripts and states.

## 5. `netbird.server`

### 5.1 What it manages

Directory `netbird:server:dir`, with:

- `docker-compose.yml`, `config.yaml` (mode 600), `dashboard.env`, rendered from templates;
- the running Compose project.

### 5.2 Requirements

- **REQ-S-1** Image versions are pinned in pillar (`netbirdio/netbird-server`,
  `netbirdio/dashboard`, `traefik`). `latest` and an image without a tag are rejected with a
  clear error.
- **REQ-S-2** The Compose project name is fixed by the top-level `name:` key (default
  `netbird`), so the Docker volumes (`netbird_netbird_data`,
  `netbird_netbird_traefik_letsencrypt`) stay the same if the directory moves.
- **REQ-S-3** `docker compose up -d` runs only when a rendered file changed or a container of
  the project is not running. With `test=true` it reports and does nothing. When `config.yaml`
  changed, the container `netbird-server` is created anew: the file is mounted, so Compose does
  not see that its content changed and would leave the old configuration running.
- **REQ-S-4** After `up`, the state waits until `GET https://<domain>/api/instance` (no auth
  needed) answers, and fails if it does not within the timeout.
- **REQ-S-5** The three secrets of `config.yaml` (`authSecret`,
  `auth.sessionCookieEncryptionKey`, `store.encryptionKey`) come from pillar. The formula never
  generates them. A missing secret is an error before any file is written. They are not in the
  rendered state, and the diff of `config.yaml` is not shown.
  Reason: with a different `store.encryptionKey` the existing database cannot be read.
- **REQ-S-6** The state never removes Docker volumes, never runs `down -v`, never deletes the
  data directory.
- **REQ-S-7** Docker itself is not installed by this formula. The state fails with a clear message if `docker compose` is absent.

### 5.3 Pillar

```yaml
netbird:
  server:
    domain: netbird.example.org
    dir: /root/netbird
    compose_project: netbird
    letsencrypt_email: admin@example.org
    images:
      server: netbirdio/netbird-server:0.85.1
      dashboard: netbirdio/dashboard:v2.102.1   # versioned separately, see ACCEPTANCE V-8
      traefik: traefik:v3.7.18
    stun_port: 3478
    docker_subnet: 172.30.0.0/24
    traefik_ip: 172.30.0.10
    log_level: info
    secrets:
      auth_secret: <from the secret store>
      session_cookie_encryption_key: <from the secret store>
      store_encryption_key: <from the secret store>
```

### 5.4 Adoption of an existing panel

A panel installed with the upstream `getting-started.sh` (combined server, Traefik) must be
adopted. The templates reproduce the files that script generates, so that the first
`test=true` on such a host shows only these differences: pinned image tags instead of `latest`,
the `name:` key, comments and whitespace. Anything else in the diff is a bug in the template.

## 6. `netbird.panel`

This is the part where a mistake is expensive: it creates and deletes access. It is built
first and test-first.

### 6.1 How it works

1. Salt renders `netbird:panel` from pillar into `<dir>/panel/desired.json` (mode 600).
2. Salt puts the script `netbird_apply.py` next to it.
3. A `cmd.run` state with `stateful` runs `netbird_apply.py apply`; its `test_name` runs
   `netbird_apply.py plan`. Both get the desired state on stdin, so that `test=true` shows the
   plan of the new pillar although the file is not written yet. The script compares the desired state with the panel and makes
   the panel match.

### 6.2 Script interface (contract)

```
netbird_apply.py plan  --desired FILE --token-file FILE [--url URL]
netbird_apply.py apply --desired FILE --token-file FILE [--url URL]
```

`--desired -` reads the desired state from stdin.

- **REQ-P-1** `plan` never sends a request other than `GET`.
- **REQ-P-2** Stdout holds exactly one JSON object for Salt `stateful` and nothing else:
  `{"changed": true|false, "comment": "...", "create": N, "update": N, "delete": N}`.
  The human-readable list of changes goes to stderr, at most 10 names per object type and
  action, then `... and N more`. Reason: Salt parses JSON only when the whole stdout is JSON;
  text before it makes the state fail (ACCEPTANCE V-1). Salt shows stderr only when `changed`
  is true, so warnings, skipped objects and the reason of a refusal are also in `comment`.
- **REQ-P-3** Exit code 0: success (changed or not). Exit code 1: refused or failed; then
  `changed` is false unless something was already changed, in which case the comment says
  exactly what was done before the failure.
- **REQ-P-4** `plan` and `apply` compute the same list of changes from the same input.
- **REQ-P-5** The token is read from `--token-file` only. It never appears in output, even in
  error messages and tracebacks. An unreadable or empty token file is an error.
- **REQ-P-6** Running `apply` twice: the second run prints `"changed": false` and sends only
  `GET` requests.
- **REQ-P-7** The script works when its files are absent in `test=true` on the very first run:
  the state reports "will be installed" instead of failing (handled in the `.sls`, see DESIGN).
  Later `test=true` runs show the plan of the new pillar, refusals included.
- **REQ-P-8** `netbird.panel` fails while rendering, before any file is written, when
  `netbird:server:dir`, `netbird:panel:url` or `netbird:panel:token` is missing.

### 6.3 Ownership: what the script may touch

- **REQ-P-10** Marker. Networks, resources, policies, name server entries and exit nodes created by the script get the text
  from `managed_marker` (default `Managed by Salt`) at the end of their `description`.
  An object is *managed* if and only if its description ends with the marker.
- **REQ-P-11** The script updates and deletes only managed objects. An object without the
  marker is never changed or deleted, with two explicit exceptions:
  `adopt: true` on a desired object (REQ-P-12) and the `absent` lists (REQ-P-13).
- **REQ-P-12** If a desired object has the same name as an existing unmanaged object, the
  script stops with an error that names it. With `adopt: true` on that object in pillar, the
  script takes it over: updates it to the desired state and adds the marker. A resource can be
  adopted only inside its own network.
- **REQ-P-13** `absent` in pillar lists objects to delete by name whether managed or not
  (`absent: {policies: [...], networks: [...], groups: [...], nameservers: [...],
  exit_nodes: [...]}`). Deleting a network deletes
  its resources and routers. Names that do not exist are not an error. A name cannot be both
  desired and absent.
- **REQ-P-14** Groups have no description in the API, so they carry no marker. Rule: a group
  named in the desired state is created if missing; **a group is deleted only through
  `absent`**. Groups created by the identity provider (`issued` is `jwt` or `integration`)
  are never created, changed or deleted, also not through `absent`; naming one is an error.
- **REQ-P-15** Peers, users, setup keys, DNS settings (`/api/dns/settings`), DNS zones, posture
  checks, the entries of the legacy `/api/routes` with another network than `0.0.0.0/0` and every
  other object type not named in §6.5 are never changed. Name server entries
  (`/api/dns/nameservers`, REQ-P-53) and exit nodes (`/api/routes`, REQ-P-50) are managed.
- **REQ-P-16** The group `All` is built in: never created, changed or deleted. It may be
  referenced by name.
- **REQ-P-17** Routers have no description, so they carry no marker. They belong to their
  network: in a managed network the router list of the pillar is the whole truth, and a router
  that is not in it is deleted. Routers of unmanaged networks are not touched.
- **REQ-P-18** The panel does not enforce unique names of peers, networks and policies, and
  groups from an identity provider may share a name with another group. If a name used in the desired
  state or in `absent` matches more than one object in the panel, the script stops with an
  error that names it. It never picks one of them.
- **REQ-P-19** Deleting a network deletes everything in it. If a managed network is no longer in
  pillar but holds resources without the marker, the script stops with an error that names
  them. Only listing the network in `absent` deletes it together with them.

### 6.4 Safety limits

- **REQ-P-20** If the panel does not answer, answers with an error status, or returns a body
  that is not the expected JSON type, nothing is changed and the exit code is 1. One
  exception: the panel answers `null` to the request for the resources of a network without
  resources. This means an empty list, but only if the network itself lists no resources too.
- **REQ-P-21** All `GET` requests needed for the plan are done before the first change. A
  failure while reading means zero changes.
- **REQ-P-22** Mass delete guard. If the plan deletes more than `limits:max_delete` objects
  (default 25) or more than `limits:max_delete_percent` (default 20) of the managed objects
  of that type, the script refuses, lists what it would delete, and exits 1. This guards
  against a pillar that rendered empty by mistake. The guard is lifted only by
  `limits:allow_mass_delete: true` in pillar. `max_delete` is compared with the sum over all
  types and always applies. The percentage is checked only for a type with more than
  `limits:percent_min_objects` (default 10) managed objects in the panel: otherwise removing
  one policy of three would need `allow_mass_delete`, and people would get used to setting it. Resources and routers that disappear together with their network are counted, also
  for a network listed in `absent`.
- **REQ-P-23** A desired state with zero networks while managed networks exist is refused
  under the same rule, whatever the limits say, unless `allow_mass_delete` is true.
- **REQ-P-24** `desired.json` is validated before any request: schema version, types, unique
  names per type (resource names: unique in the whole panel, not only in their network, because the
  panel enforces that), every referenced group exists in `groups` (or is `All`, or is an
  existing group listed in `external_groups`), valid `address` (IPv4 host, IPv4 CIDR without
  host bits, or a lower-case ASCII domain, optionally starting with `*.`), a router has either
  `peer` or `peer_groups`, a policy follows REQ-P-34. Any error stops the run with all errors
  listed. An unknown key is an error, so that a typing mistake cannot pass silently. Whether a
  group of `external_groups` exists is known only after reading the panel;
  it is checked then, before the first change.
- **REQ-P-25** Keep-out. A resource whose address equals or contains an address from
  `keep_out` (panel, gateways, identity provider) is not created; it is listed in the output
  as skipped. Reason: routing the panel or a gateway into its own tunnel breaks the VPN.
- **REQ-P-26** Order of changes: create groups, then networks, routers, resources, then
  policies, then name server entries, exit nodes, then account settings; deletions in reverse
  order (exit nodes, name server entries, policies, resources, routers, networks, groups). A policy is never left pointing at a deleted group. Exception: a managed
  resource whose name moves to another network is deleted directly before it is created there,
  because the panel refuses the same name twice. It counts as one delete and one create. The
  same applies to any resource of a network listed in `absent`. If the name is held by another
  unmanaged resource, the script stops with an error.
- **REQ-P-27** On an error in the middle of `apply` the script stops at once (no further
  changes), reports what was done, exits 1. The next run continues from the real state of the
  panel: there is no local state file to repair.
- **REQ-P-28** Token expiry. If the token expires in fewer than `limits:token_warn_days`
  (default 30) days, the comment starts with a warning. The API does not say which token of a
  user is in use: if the user has several, the one used last is taken (DESIGN §2.2). If the
  expiry cannot be read, the comment says so and the run goes on.
- **REQ-P-29** Prefix limit. A resource that is an IPv4 network with a prefix shorter than
  `limits:min_prefix` (default 8, allowed 1 to 32) is an error of validation (REQ-P-24), with the
  hint that a route for the whole internet is an exit node and no resource. Reason: a resource
  is used by every client of its groups at once, without asking; `0.0.0.0/0`, or the two halves
  `0.0.0.0/1` and `128.0.0.0/1`, would send all their traffic through the gateway. `0.0.0.0/0`
  is therefore an error with every value of `min_prefix`. Only IPv4 resources are accepted
  (REQ-P-24), so `::/0` is refused already. The check does not depend on `keep_out`.

### 6.5 Managed object types and compared fields

Only these fields are compared and written. A field not listed is left as the panel has it.

| Type | Identity | Fields |
|---|---|---|
| group | `name` | `peers` only when the key `peers` is present in pillar (list of peer names) |
| network | `name` | `description` |
| router | network + `peer` name or sorted `peer_groups` | `metric`, `masquerade`, `enabled` |
| resource | network + `name` | `address`, `enabled`, `groups` (names), `description` |
| policy | `name` | `description`, `enabled`, and its rules: `name`, `enabled`, `action`, `bidirectional`, `protocol`, `ports`, `port_ranges`, `sources`, `destinations` (group names) |
| name server entry | `name` | `description`, `enabled`, the servers (address and port), `groups` (names), `domains`, `search_domains` |
| exit node | `name` (`network_id` in the API) | `description`, `enabled`, `peer`, `groups` (names), and always `masquerade: true`, `skip_auto_apply: true` |
| account settings | single | only the keys present under `settings` in pillar, including nested `extra` |

- **REQ-P-30** Lists that are sets (group names, peer names, ports) are compared without
  regard to order.
- **REQ-P-31** Names are compared exactly, case-sensitive.
- **REQ-P-32** A router may refer to a peer by name. If that peer is not registered yet, the
  router is skipped with a warning and the run still succeeds; other objects are applied.
  Preferred form is `peer_groups`, which has no such dependency. While a router of a network
  is skipped, no router of that network is deleted: the peer may only have been renamed. A
  missing peer in `peers` of a group is left out with a warning in the same way.
- **REQ-P-33** Duplicate addresses inside one network are an error of validation (REQ-P-24).
  The pillar is responsible for removing duplicates (the example macro does it). A host
  address and the same address with `/32` are equal, here and when comparing with the panel.
- **REQ-P-34** A policy has exactly one rule: NetBird 0.85 gives every new rule of a policy the
  same id, so a second rule cannot be stored. `ports` and `port_ranges` exclude each other, and
  neither is allowed with protocol `all` or `icmp`. An existing policy with more than one rule
  is not updated: the script stops with an error that names it. With `adopt: true` the key
  `rules` may be left out: the rule in the panel then stays as it is, and the policy must exist.
- **REQ-P-35** `PUT` replaces the whole object, so every update sends back the fields this
  formula does not manage, as they were read: peers and resources of a group, posture checks
  of a policy, all account settings.
- **REQ-P-36** Under `settings` an unknown key, a read-only key (`embedded_idp_enabled`,
  `local_auth_disabled`) and a key whose value is a list of group ids (`peer_expose_groups`,
  `ipv6_enabled_groups`, `extra.network_traffic_logs_groups`) are errors of validation.

- **REQ-P-50** `exit_nodes`: a device through which people may send all their traffic. An entry has
  `peer` (name of a registered device) and at least one group in `groups`; a name has at most 40
  characters. It is written to `/api/routes` with the network `0.0.0.0/0`. Only the people in
  `groups` are offered it, and `skip_auto_apply` is always true and not a key: nobody is switched
  without choosing it. While the peer is not registered, the entry is skipped with a warning and
  an existing one stays as it is.
- **REQ-P-52** `enabled: false` on an exit node that was enabled, and its deletion, put a warning at
  the beginning of the comment, also with `test=true`: people who use it go out directly, with
  their own address, and are not told.
- **REQ-P-55** An exit node whose peer is also a router of a network in pillar (by name or through
  `peer_groups`) is an error, unless the entry says `shared_with_networks: true`. The message names
  the price: its users reach the resources of that gateway past the policies.
- **REQ-P-56** An exit node is deleted only through `absent`. A managed one that is not in pillar is
  an error with this hint, also when the key `exit_nodes` is missing as a whole.
- **REQ-P-57** If `/api/routes` does not answer as expected (it is an older part of the API and may
  go away), the run stops before any change with a message that names it.
- **REQ-P-53** `nameservers`: DNS servers that the panel gives to the clients. An entry has 1 to 3
  `servers`, each with either `peer` (name of a registered device) or `ip` (IPv4 or IPv6), and a
  `port` (default 53); at least one group in `groups`; optional `domains`. Without `domains` it
  answers for every name (`primary` in the API). `search_domains: true` needs `domains`. The
  limits of the panel are checked before any request: a name has at most 40 characters, a domain
  is lower-case ASCII without `*.`, the same server is not listed twice. The address of a `peer`
  is read from the panel, so pillar holds no NetBird address, and a gateway that was registered
  anew is followed. While a peer of an entry is not registered, the entry is skipped with a
  warning and an existing one stays as it is: fewer servers would be a risk that nobody asked for.
- **REQ-P-54** An enabled entry without `domains` that has only one server puts a warning at the
  beginning of the comment, also when nothing changes: if this server fails, the clients of the
  entry have no DNS at all.

### 6.6 Pillar

```yaml
netbird:
  panel:
    url: https://netbird.example.org
    token: <from the secret store>
    managed_marker: Managed by Salt
    limits:
      max_delete: 25
      max_delete_percent: 20
      percent_min_objects: 10  # the percentage is checked only above this number of objects
      allow_mass_delete: false
      token_warn_days: 30
      min_prefix: 8           # shorter IPv4 networks are no resource
    keep_out:                # never routed into the tunnel
      - 192.0.2.10           # panel
      - 192.0.2.20           # gateway
      - 192.0.2.30           # identity provider
    settings:
      peer_login_expiration_enabled: true
      peer_login_expiration: 86400
      extra:
        user_approval_required: true
    external_groups: []      # groups that exist and are only referenced, e.g. from the IdP
    groups:
      gw-test: {}
      vpn-users: {}
      res-servers: {}
    networks:
      servers:
        description: Servers from Salt pillar
        routers:
          - peer_groups: [gw-test]
            metric: 9999
            masquerade: true
            enabled: true
        resources:
          - name: gitlab1.example.org
            address: 198.51.100.74
            groups: [res-servers]
          - name: example-org
            address: '*.example.org'
            groups: [res-servers]
    policies:
      vpn-users-to-servers:
        enabled: true
        rules:
          - name: all
            action: accept
            bidirectional: false
            protocol: all
            sources: [vpn-users]
            destinations: [res-servers]
      Default:
        adopt: true
        enabled: false
    nameservers:
      gateways:
        description: DNS on the gateways
        servers:
          - peer: gw1.example.org
            port: 53
          - peer: gw2.example.org
            port: 53
        groups: [vpn-users]
    exit_nodes:
      internet-gw1:
        peer: gw1.example.org
        groups: [vpn-users]
        shared_with_networks: true
    absent:
      networks: [old-network]
      policies: [old-policy]
      groups: [old-group]
      nameservers: [old-dns]
      exit_nodes: [old-exit]
```

Defaults: `enabled: true` for resources, routers, policies and rules; `masquerade: true`;
`metric: 9999`; `description: ''`; the limits and the marker as shown. All other keys of a
resource, router or rule shown above are required.

### 6.7 Routes from Salt pillar

- **REQ-P-40** The resource list is ordinary pillar data, so it can be built with Jinja from
  whatever the Salt repository already knows: maps of server names to addresses, lists of
  domains, static networks. A scheduled `state.apply netbird.panel` then keeps the panel in
  step with the pillar.
  The formula ships an example (`pillar.example`) and a reusable Jinja macro that turns a
  `name: ip` map into resources: unique by address, name is the server name, sorted, so the
  rendered file is stable between runs. When several names share one address, the first in
  alphabetical order is the name and the others are listed in the description.
- **REQ-P-41** The panel does not limit the names of networks and resources, not even to
  non-empty ones, so the validator sets the rule for all names: 1 to 255 characters, printable,
  no space at the beginning or the end. The macro trims names; the validator reports the rest.
- **REQ-P-42** Rendering the same pillar twice gives a byte-identical `desired.json` (sorted
  keys, no timestamps), otherwise `file.managed` would report a change on every run.

## 7. `netbird.user_sync_authentik`

NetBird asks the identity provider again only when a peer session expires (24 hours by
default), so a user removed there keeps VPN access until then; blocking the user in NetBird
cuts it at once. The formula installs a script that does this and runs it by a systemd timer:

- **REQ-U-1** A NetBird user is blocked when the Authentik account with the same email does
  not exist, is deactivated, or is in none of `allowed_groups`.
- **REQ-U-2** Owner, local (`idp_id` `local`), service users and already blocked users are
  skipped. A user without an email is skipped and reported.
- **REQ-U-3** Never unblocks.
- **REQ-U-4** If Authentik does not answer, answers with something unexpected, returns no active
  users, or has no active user in any of `allowed_groups`, nothing is changed and the exit code
  is not zero. The last case means a renamed group or a typing mistake: in a small team
  `max_block` alone would let everybody be blocked.
- **REQ-U-5** If more than `max_block` (default 3) users would be blocked in one run, nothing
  is changed and the exit code is not zero.
- **REQ-U-6** Without `--apply` it only prints what it would do.
- **REQ-U-7** Several Authentik accounts with one email: access stays if any of them is
  active and in an allowed group.
- **REQ-U-8** Tokens are read from an environment file (mode 600, root) rendered from pillar.
  They never appear in output.
- **REQ-U-9** systemd: a oneshot service and a timer (default every minute). A failed run
  leaves the unit in the `failed` state so that monitoring can see it.
- **REQ-U-10** `test=true` of the state does not start the service.
- **REQ-U-11** If blocking one user fails, the others are still blocked; the exit code is not
  zero. Otherwise one broken user would keep access open for everybody after them.
- **REQ-U-12** `enabled: false` stops and disables the timer. The files stay.
- **REQ-U-13** A missing url, token or empty `allowed_groups` is an error: in the state while
  rendering, in the script before the first request.
- **REQ-U-14** The state is optional, and it is the only one that needs Authentik. The other states
  render and work without any key under `netbird:user_sync_authentik`. The name of the provider is in
  the name of the state, its pillar key, its directory, script and units, so that a script for
  another provider can stand beside it.
- **REQ-U-15** Until 2026-12-19 the state was called `netbird.user_sync`. When the new timer runs, the
  state removes what the old one left: the timer and the service `netbird-user-sync`, and in
  `<dir>/user_sync` the two files the old state made, `env` (with the tokens) and
  `netbird_user_sync.py`. Nothing is deleted as a whole: the directory is removed only when it is
  then empty. If it holds anything else, it stays, with a note that names it. `test=true` lists
  every path. Exactly one timer is left. With `enabled: false` the old one is removed too. On a
  host without the old files this reports no changes.

```yaml
netbird:
  user_sync_authentik:
    enabled: true
    netbird_url: https://netbird.example.org
    netbird_token: <from the secret store>
    authentik_url: https://authentik.example.org
    authentik_token: <from the secret store, a user that may only view users and groups>
    allowed_groups: [authentik Admins, DevOps, NetBird]
    max_block: 3
    interval: 1min
```

## 8. `netbird.gateway`

### 8.1 What it manages

The NetBird client package and its registration in the panel as a routing peer.

### 8.2 Requirements

- **REQ-W-1** The apt repository of NetBird and its key are configured; the package version is
  pinned in pillar and held.
- **REQ-W-2** Registration: `netbird up` with the management URL and a setup key runs only
  when the host is not registered in that panel. The setup key is passed through a root-only
  file, which is written only for a registration and removed after use, also after a failure.
- **REQ-W-3** Settings (`wireguard_port`, `disable_dns`, `disable_client_routes`) are compared
  with the client's stored configuration and changed only when one differs. A registered host
  keeps its identity (`PrivateKey` in `/var/lib/netbird/default.json` is never regenerated).
- **REQ-W-10** `dns_resolver_address` (`<IPv4 address>:<port>`, optional) is where the client runs its
  own DNS server. It is a setting like those of REQ-W-3. Without the key it is neither passed nor
  compared. Reason: by default the client takes port 53 of its NetBird address, also with
  `disable_dns`, and a DNS server of the host on `0.0.0.0:53` that starts later fails. `127.0.0.1` is
  an error: the client redirects port 53 of the address it is given to itself, and that is where
  the host asks its own DNS server.
- **REQ-W-4** `net.ipv4.ip_forward` is 1 (and `net.ipv6.conf.all.forwarding` when
  `ipv6_forwarding: true`).
- **REQ-W-5** The state never runs `netbird deregister` and never removes `/var/lib/netbird`.
  `netbird down` runs in one case only: to change a setting (REQ-W-3), directly followed by
  `netbird up`. There is no other way: on a connected client `netbird up` ignores new flags,
  prints "Already connected" and exits with 0. The users of the gateway lose it for some
  seconds. A lost SSH connection must not stop the script between the two commands, because
  Salt may reach the host through this very gateway. With hundreds of resources `netbird down` can
  give up with an error while the client is still stopping (78 seconds seen with 650): the script
  then waits until the client has stopped and goes on with `netbird up`, so that the gateway is not
  left down. Only a client that does not stop is an error, and the message says so.
- **REQ-W-6** `test=true` reports whether registration or a settings change would happen and
  does nothing.
- **REQ-W-7** The service `netbird` is enabled and running.
- **REQ-W-8** A host whose client belongs to another panel is an error, never a re-registration.
  A fresh package points to the cloud service of NetBird and counts as not registered.
- **REQ-W-9** Exit code 0 of `netbird up` proves nothing. Success is: the client reports
  `Connected`, the stored settings are the wanted ones, the identity is the same. Otherwise the
  state fails and says in which condition the gateway is left. Every command has a time limit,
  because `netbird up` can wait forever.

```yaml
netbird:
  gateway:
    management_url: https://netbird.example.org
    version: 0.85.1
    setup_key: <from the secret store>
    wireguard_port: 51820
    disable_dns: true            # the hosts run their own unbound
    dns_resolver_address: 127.0.0.153:5053   # leaves port 53 to it
    disable_client_routes: true  # a gateway serves routes, it does not consume them
    ipv6_forwarding: false
```

### 8.3 Adoption of an existing gateway

On a host that is already registered with the same panel and settings, the first run must
report no changes except possibly the package hold and the file that keeps `ip_forward` after a
reboot.

## 9. What the hosts need (documented, not managed here)

| Host | Needs | Where it is configured |
|---|---|---|
| panel | TCP 443 and 80 from anywhere (Let's Encrypt, clients), UDP 3478 (STUN) | your firewall state |
| gateway | UDP 51820 (the WireGuard port) from anywhere | your firewall state |
| panel | DNS A record, not behind an HTTP proxy such as Cloudflare (UDP would not pass) | your DNS |

Known behaviour of a gateway that the operators must know (not a defect of the formula):

- NetBird adds `-A INPUT -i wt0 -j ACCEPT` and `-A FORWARD -i wt0 -j ACCEPT` ahead of ufw:
  what VPN users can reach on the gateway is limited only by the policies in the panel.
  Therefore the built-in `Default` policy (all to all) must be disabled before real use.
- Software that watches network interfaces may react when `wt0` appears (a local Kubernetes
  was seen to restart).

## 10. Scheduled run

`netbird.panel` is meant to be applied on a schedule (for example daily) by whatever runs
your Salt jobs, so that changes of the pillar data reach the panel without a manual step.
The formula does not install a scheduler.

## 11. Traceability

Every `REQ-*` above has at least one test that names it (ACCEPTANCE.md lists the mapping).
A requirement without a test is not done. A test without a requirement means the specification
is incomplete: add the requirement first.
