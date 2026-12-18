# Acceptance criteria and test plan

Three kinds of checks: verification of assumptions (before coding), automatic tests (written
before the code they test), checks on a test instance.

## 1. Verification of assumptions

Do these first. Write the answer next to each item and correct SPEC and DESIGN when reality
differs. Items marked (host) need a read-only command on a server.

| # | Question | How | Answer |
|---|---|---|---|
| V-1 | Does `cmd.run` `stateful` with `test_name` behave as DESIGN §2.4 says in the Salt of the image? | Read `salt/states/cmd.py` inside the image built by `./.docker_build.sh` (version 3006). | **No, DESIGN was wrong.** Salt 3006.31: the whole stdout must be one JSON object; text before a JSON line fails the state (tried with the parser of the image). `test_name`, `None` in test mode and failure on a non-zero exit code work as described. REQ-P-2 and DESIGN §2.4 corrected: the list of changes goes to stderr. |
| V-2 | Is `GET /api/instance` reachable without a token? | `curl -s -o /dev/null -w '%{http_code}' https://<domain>/api/instance` | Yes. 200 without a token, body `{"setup_required":false}`; the source registers the path as a bypass of authentication. |
| V-3 | Does the 0.85 client have `netbird up --setup-key-file` and `netbird status --json`? | (host) `netbird up --help`, `netbird status --help` on the gateway | |
| V-4 | Limits for names of groups, networks, resources, policies: length, characters, uniqueness; what a duplicate returns. | OpenAPI file first; then the panel source (`management/server` in netbirdio/netbird at tag v0.85.1); last, against a test panel with a throwaway network. | From the source. Networks, resources: no limit of length or characters, even empty is accepted; groups, policies: only not empty. Unique: resource names per **account** (duplicate: 422), API groups (409). Not unique: networks, policies, groups from an identity provider. Own rule set in REQ-P-41; REQ-P-18, 24, 26 changed. Not tried on a panel. |
| V-5 | Does `DELETE /networks/{id}` remove its resources and routers? | Source, then test panel as in V-4. | Yes, in one transaction: resources, then routers, then the network (source). Deleting a resource that a reverse proxy service uses is refused. |
| V-6 | Does `PUT /accounts/{id}` need the whole `settings` object? Does a partial one reset the rest? | Source (`shared/management/http/api`, handler of accounts). Never try on the panel with a partial object. | Yes, the whole object. Missing keys are reset to zero values; a missing `extra` is kept, a partial `extra` is reset inside (source). REQ-P-35, 36 added. |
| V-7 | Can a token learn its own expiry (REQ-P-28)? | `GET /users` (field `is_current`), then `GET /users/{id}/tokens`. | Yes, with a limit: `GET /users` marks the current user, `GET /users/{id}/tokens` gives `expiration_date` and `last_used`, but not which token is in use. `GET /users/current` is refused for service users. REQ-P-28 kept. |
| V-8 | Which `netbirdio/dashboard` tag matches server 0.85.1? | Docker Hub tags, dashboard releases on GitHub, the `getting-started.sh` of that release. | No official mapping. `v2.101.0` (2026-12-07) is the first with the settings of 0.85; `v2.102.1` (2026-12-14) is the last before server 0.85.2 and is the one to pin. `v2.103.0` adds an exit node page backed by the management API, not checked against 0.85.1. |
| V-9 | Maximum page size or pagination of `GET` list endpoints with more than 1000 objects. | About 1100 resources were seen returned in one response; confirm in source. | No pagination in any `/api` list endpoint we use (source). |
| V-10 | How do clients behave with several hundred domain resources? | Experiment on a test panel: 50, 200, 700 domains; Windows and a phone; connect time, memory, whether sites open. | |

## 2. Automatic tests

Naming: the test function name or docstring contains the requirement id, for example
`test_req_p_22_refuses_mass_delete`. One requirement may need several tests.

### 2.1 `netbird_apply.py` (highest priority)

Validation (REQ-P-24, 25, 33):

- rejects: wrong schema version, missing keys, wrong types, duplicate names, unknown group in
  a resource, router, or policy, invalid address (`300.1.1.1`, `10.0.0.0/33`, `exa mple.com`,
  empty), a CIDR with host bits, an upper-case domain, duplicate address in one network (also
  `192.0.2.1` and `192.0.2.1/32`), the same resource name in two networks, a name that is
  empty, too long or has a space at the end, `latest`-style nonsense in booleans;
- rejects in policies (REQ-P-34): no rule, two rules, `ports` together with `port_ranges`,
  ports with protocol `all` or `icmp`; in routers: both or neither of `peer`, `peer_groups`;
- rejects in settings (REQ-P-36): unknown, read-only and group id keys;
- accepts: host IP, CIDR, domain, `*.domain`, group `All`, groups from `external_groups`;
- reports all errors at once, not only the first;
- a resource equal to a keep-out address is skipped; a CIDR that contains a keep-out address
  is skipped; both are named in the output; neighbours are not affected.

Planning, pure functions (REQ-P-4, 10..18, 26, 30..32, 34, 35):

- empty panel plus desired state gives creates in the right order;
- equal states give an empty plan;
- each compared field of each type, changed alone, gives exactly one update;
- a field we do not own, changed in the panel, gives no update;
- list order differences give no update;
- managed object missing from desired gives a delete; unmanaged one does not;
- same name, unmanaged: error; with `adopt: true`: update that adds the marker;
- `absent` deletes managed and unmanaged; absent name that does not exist is fine;
- groups: never deleted without `absent`; `jwt` and `integration` groups untouchable; `All`
  untouchable;
- router by missing peer name: skipped with a warning, rest applied;
- an extra router in a managed network is deleted, in an unmanaged network it is not;
- two networks, policies or groups with one name in the panel: error when the name is used;
- a host address that the panel returns with `/32` gives no update;
- a resource that moves to another network: delete directly before create;
- an update of a group keeps its resources, of a policy its posture checks and rule id, of the
  settings every key we do not own (the fake resets what is missing, as the panel does);
- an existing policy with two rules: error;
- deletions are ordered policies, resources, routers, networks, groups.

Guards (REQ-P-20..23, 27):

- more deletes than `max_delete`, and more than `max_delete_percent`: refused, exit 1, zero
  non-GET requests; with `allow_mass_delete` it proceeds;
- zero desired networks with managed networks present: refused;
- panel returns 500, 401, HTML, a JSON list where an object is expected, a timeout: exit 1,
  zero non-GET requests;
- failure on the third change of five: two done, three not attempted, comment lists what was
  done, exit 1; a following run finishes the rest.

Contract (REQ-P-1..7, 28):

- `plan` sends only GET (assert on the fake's request log);
- second `apply` sends only GET and prints `"changed": false`;
- the whole stdout is one JSON object with the required keys in every exit path, including
  errors; the list of changes is on stderr; warnings and refusals are also in `comment`;
- long lists are cut to 10 names plus a count;
- the token never appears in stdout or stderr, also when the server echoes headers in an
  error and when an exception is raised;
- token file missing, empty, unreadable: exit 1;
- token expiring within the limit: warning in the comment.

Scale: 1200 resources desired, equal panel: plan in under 5 seconds on the fake; adding one
resource sends exactly one POST.

### 2.2 `netbird_user_sync.py` (REQ-U-1..8)

Cases:
active and allowed (kept), deactivated, not in an allowed group, not found, two accounts with
one email of which one is active, owner, local user, service user, user without email, limit
exceeded, Authentik down, Authentik returns an empty list, paging of Authentik, dry run
changes nothing, second run after apply does nothing.

### 2.3 `netbird_gateway.py` (REQ-W-2, 3, 5, 6)

With a fake `default.json` and a fake `netbird` command on `PATH`: not registered gives
"register"; registered with equal settings gives nothing; one setting differs gives "change";
another management URL gives an error (never re-register silently); the key is not printed;
`plan` runs no changing command.

### 2.4 `.sls` rendering

For each state with the example pillar: renders without error; contains the expected state
ids; no secret appears in a `name` or `cmd`; `latest` image is rejected (REQ-S-1); missing
secret is an error (REQ-S-5); `desired.json` rendered twice is byte-identical (REQ-P-42);
the Compose template rendered with the test instance values equals the snapshot except for
the expected lines (REQ-G-8).

## 3. Checks on a test instance

One step at a time, `test=true` before every apply. Order matters.

| # | Check | Pass when |
|---|---|---|
| A-1 | `state.apply netbird.user_sync test=true`, then apply, on the panel host | timer active; a journal line every minute; a deactivated test user is blocked within two minutes |
| A-2 | `state.apply netbird.server test=true` on the panel host | diff shows only what SPEC §5.4 allows |
| A-3 | `state.apply netbird.server` | containers up, same volumes, dashboard opens, existing peers connected, login through Authentik works |
| A-4 | `state.apply netbird.server` again | zero changes |
| A-5 | `state.apply netbird.gateway test=true`, then apply, on the gateway | no re-registration, peer keeps its NetBird IP, other services of the host untouched |
| A-6 | `state.apply netbird.panel test=true` with a small pillar (one network, three resources) | plan lists exactly these creates |
| A-7 | apply A-6, then again | objects exist with the marker; second run zero changes |
| A-8 | change one resource by hand in the dashboard, run again | it is put back; nothing else changes |
| A-9 | create an unmanaged object by hand, run again | it is left alone |
| A-10 | remove one resource from pillar, run | exactly one delete |
| A-11 | empty the resource list in pillar, run | refused by the mass-delete guard, nothing deleted |
| A-12 | full route list from pillar (about 1100 resources) | all created; desktop and phone clients get them; second run zero changes; run time recorded |
| A-13 | `Default` policy disabled through pillar | from a client: gateway ports closed, resources still reachable |
| A-14 | add a server to `ip/*` pillar, run the daily command | one resource appears |
| A-15 | wrong API token in pillar | state fails, nothing changed, the token is not in the output |

## 4. Definition of done for the first version

All REQ have tests and the tests pass under Python 3.8 and the local Python; V-1 to V-9
answered; A-1 to A-15 passed on a test instance; README and `pillar.example` written.

## 5. Requirement to test mapping

Fill in while writing tests: one line per requirement, `REQ-id: test names`. A requirement
with an empty line is not done.
