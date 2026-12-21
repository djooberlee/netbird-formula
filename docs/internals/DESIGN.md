# netbird-formula: design

How the specification ([SPEC.md](SPEC.md)) is implemented.

## 1. Repository layout

```
netbird-formula/
  AGENTS.md                 rules for contributors and coding agents (CLAUDE.md is a symlink)
  README.md                 short human overview (write last)
  Makefile                  checks for development, see §7
  pillar.example            full example, test instance values replaced by placeholders
  netbird/                  the Salt state tree, linked into a Salt repo as salt/netbird
    init.sls                includes nothing by default; documents the four states
    map.jinja               pillar access and the check for required keys
    server.sls
    panel.sls
    user_sync_authentik.sls
    gateway.sls
    macros.jinja            resources_from_map() for pillars (REQ-P-40). Salt looks for the
                            imports of a pillar file only in the pillar tree: link it there
    files/
      docker-compose.yml.jinja
      config.yaml.jinja
      dashboard.env.jinja
      netbird_apply.py
      netbird_user_sync_authentik.py
      netbird_gateway.py
      netbird-user-sync-authentik.env.jinja
      netbird-user-sync-authentik.service.jinja
      netbird-user-sync-authentik.timer.jinja
  tests/
    fake_netbird.py         in-memory fake of the panel API (http.server)
    fake_authentik.py
    requirements-dev.txt    pinned tools for the Makefile, never needed by the scripts
    unit/test_apply_*.py, test_user_sync_authentik.py, test_gateway.py, test_sls_render.py
  docs/
    quickstart.md pillar.md states.md operations.md troubleshooting.md security.md
    development.md          for users and contributors
    internals/              SPEC.md DESIGN.md ACCEPTANCE.md
```

## 2. `netbird_apply.py`

One file, standard library only, importable as a module for tests (`main(argv)` returns the
exit code; no work at import time).

### 2.1 Flow

```
load desired.json -> validate (REQ-P-24) -> read token file
-> GET everything (groups, peers, networks, per network resources and routers, policies, name servers, routes, accounts)
-> build actual model (ids replaced by names) -> diff -> plan (ordered list of actions)
-> guards (REQ-P-11..14, 22, 23, 25) -> plan: print and exit
                                     -> apply: execute actions in order, stop on first error
-> human lines to stderr, one JSON object to stdout (also on every error path)
```

Pure functions, each unit-tested without HTTP: `validate(desired)`, `normalise_actual(raw)`,
`diff(desired, actual)`, `check_guards(plan, actual, limits)`, `render(plan)`.
One thin class does HTTP (`Api.get/post/put/delete`), replaced by the fake server in tests.

`desired.json` is the pillar `netbird:panel` without `token` and `url`, plus
`"schema_version": 1`. A `token` key in it is an error of validation.

Redirects are not followed: the request carries the token and would take it to another host.

The description written to the panel is `<description> | <marker>`, or the marker alone.

### 2.2 API used (NetBird 0.85.1; schema: `shared/management/http/api/openapi.yml` in netbirdio/netbird at tag v0.85.1)

Header `Authorization: Token <personal access token>`, base `<url>/api`.

| Object | Endpoints | Request fields (`*` required) |
|---|---|---|
| groups | `GET/POST /groups`, `GET/PUT/DELETE /groups/{id}` | `name*`, `peers` (ids), `resources` |
| peers | `GET /peers` (read only: name to id) | |
| networks | `GET/POST /networks`, `PUT/DELETE /networks/{id}` | `name*`, `description` |
| resources | `GET/POST /networks/{id}/resources`, `PUT/DELETE .../{rid}` | `name*`, `address*`, `enabled*`, `groups*` (ids), `description` |
| routers | `GET/POST /networks/{id}/routers`, `PUT/DELETE .../{rid}` | `peer` or `peer_groups` (ids), `metric*`, `masquerade*`, `enabled*` |
| name servers | `GET/POST /dns/nameservers`, `PUT/DELETE /dns/nameservers/{id}` | `name*` (1 to 40 characters, unique), `description*`, `nameservers*` (1 to 3: `ip*`, `port*`, `ns_type*` always `udp`), `enabled*`, `groups*` (ids, not empty), `primary*` (true if and only if `domains` is empty), `domains*`, `search_domains_enabled*` |
| policies | `GET/POST /policies`, `PUT/DELETE /policies/{id}` | `name*`, `enabled*`, `description`, `rules*`: `name*`, `enabled*`, `action*` (accept, drop), `bidirectional*`, `protocol*` (all, tcp, udp, icmp, netbird-ssh), `ports`, `port_ranges`, `sources`, `destinations` (ids) |
| account | `GET /accounts` (list with one item), `PUT /accounts/{id}` | `settings*` (whole object: read, change the keys we own, write back) |
| token expiry | `GET /users` (the item with `is_current`), `GET /users/{userId}/tokens` | `expiration_date`, `last_used` |

Notes:

- `PUT` replaces the object: always send every required field, taken from the desired state
  merged over the actual object for fields we do not own.
- Groups in responses carry `issued` (`api`, `jwt`, `integration`) and their peers and
  resources; a resource's `groups` come back as objects with `id` and `name`.
- `PUT /groups/{id}` without `peers` or `resources` empties that list. Always send both.
- An empty list may come back as `null` or be missing (`peers` and `resources` of a group,
  tokens, `sources` of a rule). `normalise_actual` turns both into `[]`.
- The resource `type` (`host`, `subnet`, `domain`) is derived by the panel from `address`. A
  host comes back with `/32`; a subnet with host bits and a domain come back as they were sent.
- Resource names are unique per account: a duplicate gives 422 (`InvalidArgument`). A duplicate
  API group gives 409. Networks and policies accept duplicates without an error.
- A policy silently drops group ids that do not exist. Resolve every name before sending.
- With several rules in a policy, `GET` leaves out source groups that an earlier rule already
  named. Such a policy can therefore not be written back safely (REQ-P-34).
- Send the existing rule `id` when updating a policy. A rule has either `sources` or
  `sourceResource` (same for destinations): when we write one, leave out the other.
- `DELETE /groups/{id}` is refused with 400 while a resource, policy, router, setup key, user,
  route or name server group still uses the group. Report the message of the panel.
- List endpoints under `/api` have no pagination. One exists only under `/api/v1alpha1`.
- The panel can limit requests per token (`NB_API_RATE_LIMITING_ENABLED`, off by default, then
  a burst of 500 and 6 per minute). 429 is an error like any other: stop (REQ-P-27).
- `GET /users/current` refuses service users with 403: use the list. `last_used` is written at
  most once a minute, so with several tokens the newest `last_used` is ours, or nearly so; on
  a tie take the earlier expiry.
- The legacy `/api/routes` is a different, older mechanism. Only exit nodes (`0.0.0.0/0`) use it,
  because NetBird 0.85.1 has no other way. `PUT` resets what is missing: `metric`, `keep_route` and
  `access_control_groups` are sent back as read.
- `PUT /accounts/{id}` requires the complete `settings` object: a missing key is reset to its
  zero value, and a missing key inside a supplied `extra` too. Send back what `GET` returned
  with our keys replaced, without the two read-only keys and without `onboarding`.
  `network_range` and `network_range_v6` in `GET` are the effective ranges, also when nobody
  set them; sending them back keeps the ranges as they are. The fake must reset missing keys,
  so that a partial `PUT` fails the tests.

### 2.3 What is unknown and must be measured (see ACCEPTANCE "verification")

Behaviour of clients with hundreds of domain resources (V-10) and the flags of the gateway
client (V-3). The other questions are answered in ACCEPTANCE §1.

### 2.4 `panel.sls`

```
netbird_panel_dir            file.directory  <dir>/panel  700
netbird_panel_token          file.managed    <dir>/panel/token         600, contents_pillar, show_changes: False
netbird_panel_script         file.managed    <dir>/panel/netbird_apply.py  700, source salt://netbird/files/netbird_apply.py
netbird_panel_desired        file.managed    <dir>/panel/desired.json  600, contents: pillar | json(sort_keys, indent) , show_changes: True
netbird_panel_apply          cmd.run
    name:  python3 <dir>/panel/netbird_apply.py apply --desired - --token-file ... --url ...
    stdin: the same text as desired.json
    stateful:
      - test_name: <guard> python3 <dir>/panel/netbird_apply.py plan --desired - ...
    require: the three files
```

Two traps of `test=true` (REQ-P-7):

1. First run: script and files are not on the host yet, so `test_name` cannot run them. Use a
   shell guard in `test_name`: if the script is missing print the stateful line
   `{"changed": true, "comment": "netbird_apply.py will be installed, then the panel is compared"}`.
2. Later runs: in test mode `file.managed` does not write the new `desired.json`, so `plan`
   would compare the *old* desired state and hide the deletes that are about to happen.
   Therefore the desired state goes through stdin (a command line has a size limit, stdin has
   not). The file on the host is for the diff in the state output and for runs by hand.
   A new token or a new script is used only after an apply; `plan` runs with the old ones.

To see the plan before the very first change, install only the files and run the test again:
`state.apply netbird.panel exclude='[{"id": "netbird_panel_apply"}]'`.

Salt `stateful` behaviour to rely on (checked in Salt 3006.31, `salt/states/cmd.py`, V-1):

- the **whole** stdout is parsed as one JSON object. If that fails, only its last line is
  parsed, and only as `key=value`. Text followed by a JSON line fails the state;
- `changed` and `comment` are taken from it; when `changed` is true the other keys and stderr
  become the state's changes. When it is false nothing but `comment` is shown;
- in test mode with `test_name` that command is executed instead, and the result is `None`
  when it reports a change;
- a non-zero exit code makes the state fail, also in test mode.

## 3. `server.sls`

- `test.fail_without_changes` with `unless: docker compose version` (REQ-S-7).
- `file.managed` for the three files from templates that reproduce the files of upstream
  `getting-started.sh` (REQ-G-8), comments included. The templates read the secrets from pillar
  themselves, so the rendered state does not hold them.
- `docker compose up -d` with `onchanges` on the Compose file and `dashboard.env` (Compose sees
  a change in either); `up -d --force-recreate --no-deps netbird-server` with `onchanges` on
  `config.yaml`; `up -d` with `unless` "all three services run" for a stopped container.
- A command that asks `/api/instance` until it answers, only after one of these commands ran. Not
  `http.wait_for_successful_query`: with `test=true` Salt 3006 sends no request but still repeats
  the query until the time is over, so every test run with a change would take three minutes.

Pinning: `netbirdio/netbird-server` has version tags (0.85.1, 0.85.2). `netbirdio/dashboard` is
versioned separately (`v2.102.1`) and upstream publishes no table of matching versions. Rule:
take the last dashboard release published before the next server release (V-8).

A restart of `netbird-server` interrupts the management and relay connections of all clients
for some seconds; established direct tunnels survive. Therefore `up -d` must never run without
a real change (REQ-S-3).

## 4. `gateway.sls` and `netbird_gateway.py`

Native states: `file.managed` for the key and the source list of apt, `pkg.installed` (version,
hold), `sysctl.present`, `service.running`. The key of the package repository is a file of the
formula (fingerprint EFE3 7DF0 47DF 7CCD F1FC 54FA 83F7 9AD0 2977 8355), byte for byte what the
installation guide of NetBird produces, so nothing is downloaded and trusted during an apply.

`netbird_gateway.py plan|apply|registered --management-url ... --wireguard-port ...
[--disable-dns] [--disable-client-routes] --setup-key-file ...` reads
`/var/lib/netbird/default.json` and `netbird status --json` and decides:

| `daemonStatus` | URL in the configuration | Action |
|---|---|---|
| `NeedsLogin`, `LoginFailed`, `SessionExpired` | wanted, or the cloud default | register: `up` with the key file and all flags |
| `Connected` | wanted, settings equal | nothing |
| `Connected` | wanted, settings differ | `down`, then `up` with all flags |
| `Idle` (somebody ran `down`) | wanted | `up` with all flags |
| any other combination | another | error (REQ-W-8) |
| `Connecting`, no answer | any | wait up to a minute, then error |

`SessionExpired` is also what a client reports after its peer was deleted in the panel.

The setup key file is a `file.managed` state with `unless: netbird_gateway.py registered`, which
succeeds whenever no registration is needed. So the key is on the host only for the moment of a
registration, and it is not in the rendered state.

Observed with the real client and server 0.85.1 in containers, see ACCEPTANCE V-3.

## 5. `user_sync_authentik.sls`

`file.managed` for the script and an environment file (600) in `<dir>/user_sync_authentik`, and for two
units; `systemctl daemon-reload` when a unit changed; `service.running` with `enable` for the
timer, which is restarted when its file changes.

- The environment file is a template with `source`, so the tokens are not in the rendered state.
  Templates for `source` must not import other files: `salt-ssh` would not ship them.
- Values in it are in double quotes with `\`, `"`, `$` and a backquote escaped. systemd and `sh`
  read that the same way, so the tests read the file with `sh`. `ALLOWED_GROUPS` is a JSON list,
  because a group name may hold a comma.
- The last three states remove the units and the directory of the former `netbird.user_sync`
  (REQ-U-15). They require the new timer, so a failure before that leaves the old one running. For a
  moment both run; blocking a user twice does no harm. `service.dead` on a unit that does not exist
  is a success without changes.
- `OnUnitActiveSec` also counts from a failed run, so the timer goes on after a failure (tried
  with systemd 259).

## 6. Tests

- `pytest`, no network: HTTP goes to `tests/fake_netbird.py`, an in-memory implementation of
  the endpoints in §2.2 that also records every request (to assert "only GET").
- `.sls` rendering tests (`tests/render.py`): render each state and `pillar.example` with plain
  Jinja and stand-ins for the filters of Salt, and assert on the produced states.
- `tests/unit/test_docs.py` compares the documents with the code (REQ-G-10). Pillar keys come from
  `pillar.example`, from the states and templates, and from the validator itself, which is watched
  while it checks a full example. Messages are all texts with a space in the scripts, so a new one is
  found without a list; what is not a message is named in the test. Variable parts are written as
  `<name>` in the document.
- Integration checks on a test instance are listed in ACCEPTANCE.md.

## 7. Makefile

`make check` is what passes before every commit; `make help` lists the targets.

| Target | What it does |
|---|---|
| `test` | `pytest` with the local Python (3.10 or newer, the pinned tools need it) |
| `test-py38` | the same tests in `python:3.8-slim`, the repository is mounted read-only |
| `lint` | `ruff` for Python (with 3.8 as the target), `yamllint` for the YAML fixtures and for `pillar.example` after rendering: PyYAML accepts a duplicate key silently, `yamllint` does not |
| `coverage` | lines and branches of `netbird/files/*.py`; fails below `COVERAGE_MIN` percent |
| `leak-check` | searches the working copy and the index for the patterns of the file `LEAK_PATTERNS` |

- The tools live in a virtual environment outside the working copy (`VENV`, by default in the cache
  directory of the user), made from `tests/requirements-dev.txt` and renewed when that file changes.
  Byte code, caches and coverage data are not written to the working copy.
- `LEAK_PATTERNS` has no default and the list is never in this repository: it would itself name what
  must not leak. The file holds one extended regular expression per line. A missing or empty file, an
  empty line (it would match everything) and an error of `git grep` all fail: the check must never
  pass without having searched.
- `leak-check` reads tracked and new files, not ignored ones, and the index separately, because what
  is staged can differ from the file on disk. It does not read commit messages.

