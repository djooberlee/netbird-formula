# Troubleshooting

The messages are exactly those of the formula. `<...>` stands for a part that changes. A test makes sure that no
message is missing here.

## How a failure looks in Salt

The state has `Result: False` and the message is in `Comment`. For `netbird.panel` there are two kinds:

- `Refused, nothing was changed: <reasons>`: the pillar or the plan is wrong. Several reasons are separated by
  `;`.
- `Failed: <reason>`: the panel did not answer as expected. If something had been changed before, the comment ends
  with `. Already done: <changes>`.

After both fix the cause and run again. There is no state file to repair: every run compares with the real
panel.

The comment of a good run:

| Message | Meaning |
|---|---|
| `The panel matches the pillar` | nothing to do |
| `The panel <result>: create <n>, update <n>, delete <n>` | the result is `would change` with `test=true` and `was changed` after an apply |
| `. Note: <notes>` | something was skipped, see [notes](#notes-that-are-not-errors) |

## Messages while a state is rendered

Nothing was done on the host.

| Message | Meaning | What to do |
|---|---|---|
| `netbird-formula: pillar key <path> is missing or empty` | a required key is not there, or the secret store gave an empty value | set the key, see [pillar.md](pillar.md); check the access to the secret store |
| `netbird-formula: <path> needs a fixed version, not latest or an empty one` | an image has no version | write the version, for example `traefik:v3.7.18` |
| `netbird-formula: netbird:gateway:version needs a fixed version, not latest` | the same for the client | write the version |

## Messages of `netbird.server`

| Message | Meaning | What to do |
|---|---|---|
| `docker compose is not installed on this host, install Docker with the Compose plugin first` | `docker compose version` fails | install Docker and the plugin |
| `<url> does not answer` | the containers were started, but the panel did not answer within 180 seconds | check DNS, ports and the certificate; read `docker compose logs --tail 50` in the directory of the panel |

## Messages of `netbird.panel`

### Errors in the pillar

They begin with the place, for example `network 'servers' resource 'app1.example.org': ...`. All errors of one
run are listed together. The panel was not asked yet.

| Message | Meaning | What to do |
|---|---|---|
| `unknown key '<key>'` | typing mistake, or the key is at the wrong level | compare with [pillar.md](pillar.md) |
| `key '<key>' is missing` | a required key is not there | add it |
| `key 'rules' is missing` | a policy has no rule; allowed only with `adopt: true` | add the rule |
| `must be a mapping` | a list or a text where keys are expected; often wrong indentation | fix the YAML; an empty group is `name: {}` |
| `<key> must be of type <type>` | for example `"true"` in quotes instead of `true`, or a bare `off`, which YAML reads as false | write the right type |
| `<key> must be between <number> and <number>` | number out of range | correct it |
| `<key> must be a list of names` | the list holds something that is not a text, or an empty one | write `[name1, name2]` |
| `<key> must not be empty` | a policy needs sources and destinations | add a group |
| `<key> must be one of: <values>` | `action` or `protocol` is wrong | take one of the values |
| `name must have 1 to <number> printable characters and no space at the beginning or the end` | invalid name | correct it |
| `name is used more than once, in: <networks>` | the panel allows a resource name only once in all networks | give one of them another name |
| `address '<address>' is not an IPv4 address, an IPv4 network without host bits or a lower-case domain` | for example `10.0.0.5/24` or a capital letter | write `10.0.0.0/24` or lower case |
| `address <address> is shorter than limits:min_prefix <number>; a route for the whole internet is an exit node, not a resource` | a resource such as `0.0.0.0/0`, `0.0.0.0/1` or `10.0.0.0/7` | list the real networks; if a network that large is right, lower `limits:min_prefix` |
| `address <address> is already used by '<name>'` | the same address twice in one network | keep one; the macro `resources_from_map` does this |
| `'<address>' is not an IPv4 address` | wrong entry in `keep_out` | only single IPv4 addresses are allowed |
| `<key>: group '<name>' is not in groups or external_groups` | a group is used, but not declared | add it to `groups`, or to `external_groups` if it exists already |
| `is in groups and in external_groups` | a group is either yours or external | remove one entry |
| `is built in and cannot be managed` | the group `All` | remove it from `groups`; you may still use it |
| `group '<name>' is built in and cannot be deleted` | `All` in `absent` | remove it |
| `<kind> '<name>' is also desired` | the same name in `absent` and in the pillar | decide for one |
| `needs either peer or peer_groups` | a router has both or none | keep one |
| `is listed more than once` | the same router twice | remove one |
| `the name is longer than <number> characters` | the panel allows only short names for name server entries and exit nodes | shorten it |
| `must have 1 to 3 servers, not <number>` | limit of the panel | make a second entry for other domains, or remove a server |
| `needs either peer or ip` | a name server has both or none | keep one |
| `'<address>' is not an IP address` | `ip` of a name server holds a name or a network | write the address, or use `peer` |
| `is listed twice` | the same name server with the same port | remove one |
| `'<domain>' is not a lower-case domain without a wildcard` | a capital letter, `*.` or an address in `domains` | write `example.org`; names below it are included |
| `search_domains needs domains` | there is nothing to add to a short name | set `domains`, or remove `search_domains` |
| `must have exactly one rule` | NetBird 0.85 cannot store more | make two policies |
| `port '<port>' is not valid` | not 1 to 65535 | correct it; ranges go into `port_ranges` |
| `port range <start>-<end> is not valid` | the start is after the end | swap them |
| `use either ports or port_ranges` | both are set | make two policies |
| `ports are not allowed with protocol <protocol>` | `all` and `icmp` have no ports | use `tcp` or `udp` |
| `must not be empty or have spaces around it` | wrong `managed_marker` | write a text; with an empty one every object would look managed |
| `desired state: is empty` | only when you run the script by hand with an empty file | use `desired.json` of the state |
| `must be <number>` | `schema_version` is wrong, only when you run the script by hand | use `desired.json` of the state |
| `key 'token' does not belong here, use --token-file` | a token in `desired.json`, only by hand | remove it |

### Names and ownership

The panel was read, nothing was changed.

| Message | Meaning | What to do |
|---|---|---|
| `<kind> '<name>' exists and is not managed by this formula; set adopt: true to take it over` | an object with this name was made by hand, or its marker was removed | [take it over](operations.md#take-over-an-existing-object), or choose another name |
| `resource <name>: the name is taken by an unmanaged resource of network '<network>'` | another network holds a resource with this name, made by hand | delete or rename it there |
| `<kind> '<name>': the panel has more than one with this name` | the panel allows this for networks, policies and devices; the formula does not guess | rename or delete one in the dashboard |
| `group '<name>' does not exist in the panel` | a group of `external_groups` is missing | create it, or wait until the identity provider has sent it |
| `group '<name>' comes from the identity provider; list it in external_groups` | such a group cannot be managed here | move it from `groups` to `external_groups` |
| `group '<name>' comes from the identity provider and cannot be deleted` | it is in `absent` | remove it from there |
| `exit node '<name>': its peer is a gateway of network '<network>', so its users reach the resources there past the policies; set shared_with_networks: true if you want this` | see [the price](topologies.md#an-exit-node-on-a-gateway-of-networks) | set the key, or take a server that is no gateway |
| `exit node '<name>' is not in the pillar; to delete it, list it in absent` | deleting it would send its users out directly, so it is never done silently | put it back, or list it in `absent:exit_nodes` |
| `policy '<name>' has no rules in pillar and does not exist in the panel` | `adopt: true` without `rules`, but there is nothing to take over | check the name, or add the rule |
| `policy '<name>' has <number> rules in the panel, only one is supported` | somebody added a rule by hand | split it into several policies in the dashboard |
| `network '<name>' left the pillar but holds unmanaged resources (<names>); list it in absent to delete them too` | deleting the network would also delete what was made by hand | move these resources, or list the network in `absent` |

### Deletion limits

The run would delete more than the limits allow. Nothing was changed. The message lists what would go.

| Message | Meaning | What to do |
|---|---|---|
| `<number> objects would be deleted, max_delete is <number>` | too many in total | first find out why: is a pillar file empty, or a map renamed? |
| `<number> of <number> managed objects of type <type> would be deleted, max_delete_percent is <number>%` | too large a part of one type | the same |
| `pillar has no networks but the panel has <number> managed ones` | almost always a mistake in the pillar | the same |
| `would delete: <changes>` | the list, at most 10 names of each type | read it |
| `if this is intended, set limits:allow_mass_delete: true for one run` | the way to do it on purpose | see [operations](operations.md#make-a-large-deletion-on-purpose) |

### Answers of the panel

If it happens while reading, nothing was changed.

| Message | Meaning | What to do |
|---|---|---|
| `<request>: status <code><reason>` | the panel refused the request | see the table of codes below |
| `<request>: no answer (<type>: <reason>)<hint>` | DNS, network, firewall or certificate; or the panel is down | ask the panel from the same host with `curl`; see [the panel is down](#the-panel-is-down) |
| `, it is not known whether this change was made` | the connection broke during a change | run again: it compares with the real state |
| `<request>: the answer is not JSON` | something else answers at this address, for example a proxy or a login page | check `url` |
| `GET <path>: the answer is not a list` | unexpected answer. Old versions of the formula also said this for a network without resources, because the panel sends `null` there instead of an empty list | update the formula; otherwise the API has changed |
| `GET <path>: the answer has an item without an id` | unexpected answer | check that the version of NetBird is supported |
| `POST <path>: the answer has no id` | the same, after a creation: the object may exist | run again |
| `the panel has no address for peer '<name>'` | unexpected answer: a registered device without a NetBird address | look at the device in the dashboard |
| `the panel sent a name server that is not an object` | unexpected answer | check that the version of NetBird is supported |
| `GET /accounts: expected one account, got <number>` | unexpected answer | check that the version of NetBird is supported |
| `the panel sent an object whose '<key>' is not of type <type>` | the same | the same |
| `the panel sent a policy rule that is not an object` | the same | the same |

Codes of the panel:

| Code | Usual cause | What to do |
|---|---|---|
| 401 | the token is wrong or expired, or the database does not fit the `store_encryption_key` | [replace the token](operations.md#replace-the-api-token) |
| 403 | the service user is not an administrator | give it the role admin |
| 404 with `invalid token` | the token was deleted in the panel | replace the token |
| 400 while deleting a group | something still uses the group; the message says what | remove that use first |
| 422 | the panel does not accept a value, for example a name that exists already | read the reason in the message |
| 429 | too many requests; the panel can limit them | wait, then run again |
| 301, 302 | redirects are not followed, because they would carry the token away | write the final address into `url` |
| 502, 503 | Traefik answers, the server behind it does not | look at the container `netbird-server` |

### Token and arguments

| Message | Meaning | What to do |
|---|---|---|
| `cannot read the token file: <reason>` | the file is not there or not readable; with the state this does not happen | apply the state instead of running the script by hand |
| `the token file is empty or does not hold one token` | the value has a space or a line break inside | correct it in the secret store |
| `--url must start with https:// or http://` | wrong `url` | correct it |
| `cannot read <file>: <reason>` | wrong path of `--desired`, only by hand | correct it |
| `<file> is not valid JSON: <reason>` | broken file, only by hand | apply the state again |
| `wrong arguments: <reason>` | only by hand | see `--help` |

### Stopped in the middle

| Message | Meaning | What to do |
|---|---|---|
| `stopped at <change> <type> <name>: <reason>. Not attempted: <number>` | the panel refused one change; the ones before it are made, the ones after it are not | fix the reason, run again |
| `done before the failure:` | beginning of the list in the output | nothing |
| `Failed: unexpected <type>: <reason>` | an error in the script itself; `netbird.gateway` says it without `Failed:` | report it, without tokens |

### Notes that are not errors

The run was successful. The notes are at the end of the comment, a warning is at its beginning.

| Message | Meaning | What to do |
|---|---|---|
| `resource <name>: <address> holds a keep_out address, skipped` | the resource contains the panel, a gateway or the identity provider | nothing, if intended; otherwise use smaller networks |
| `router <name>: the peer is not registered, skipped` | the gateway is not in the panel yet, or has another name | register it, then run again; better use `peer_groups` |
| `group '<name>': peer '<name>' is not registered, left out` | the same for a device in `peers` | the same |
| `name server entry '<name>': peer '<name>' is not registered, skipped` | the device is not in the panel, or has another name. The entry is not created, an existing one stays as it is | register it, or correct the name |
| `exit node '<name>': peer '<name>' is not registered, skipped` | the same for an exit node | the same |
| `WARNING: exit node '<name>' is switched off or deleted: people who use it go out directly, with their own address.` | the client does not tell them | tell them before you apply |
| `WARNING: name server entry '<name>' has only one server: if it fails, its clients have no DNS.` | the entry answers for every name and has no second server | add a server on another gateway, or limit the entry with `domains` |
| `WARNING: the API token expires in <number> days.` | renew it by hand | [replace it](operations.md#replace-the-api-token) |
| `the expiry date of the token could not be read` | there will be no warning before it expires | note the date yourself |
| `netbird_apply.py will be installed, then the panel is compared` | first `test=true`: there is no plan yet | see the [quickstart](quickstart.md#7-describe-groups-a-network-and-a-policy) |

## Messages of `netbird.gateway`

| Message | Meaning | What to do |
|---|---|---|
| `the client is registered with <url> and has the wanted settings` | nothing to do | nothing |
| `register with <url>` | the client is not registered; with `test=true` it begins with `would` | nothing, if this is a new gateway. Otherwise the device was deleted in the panel |
| `change <setting>: <old> -> <new>` | a setting differs | before applying, know that users are disconnected for some seconds |
| `connect the stopped client` | somebody ran `netbird down` | nothing, if it should run again |
| `done: <what>` | it was done | nothing |
| `the client will be installed, then registered if it is not yet` | first `test=true` | nothing |
| `the client will be installed and registered` | the script is there, the package is not | nothing |
| `the client belongs to <url>, not to <url> (state: <state>); it is not registered again automatically` | the host is in another panel, or the address of the panel was changed | check `management_url`. Moving a client to another panel is not supported by the formula |
| `there is no setup key in <file>` | a registration is needed, but the key was not written | look at the state `netbird_gateway_setup_key` above it |
| `the registration failed: <reason>` | often `setup key is invalid`: expired, used up, deleted | create a new key, put it into the secret store |
| `the gateway is NOT CONNECTED, netbird up failed twice: <reason>. Run on the host: netbird up` | the setting was changed, but the client did not come back. **Users have no access now** | log in to the host by its public address and run `netbird up` |
| `netbird up ended, but <problems>` | the command reported success, the check did not; the next four rows are the problems | look at `netbird status -d` |
| `the client is not connected: <state>` | the panel cannot be reached from the gateway | check DNS and the way to the panel |
| `the management URL is <url>` | the client did not take the address | run again |
| `not applied: <setting>` | the client did not take a setting | run again; check the version of the client |
| `the identity of the client has changed` | it is a new device for the panel, with a new address | check groups and whitelists |
| `the client did not stop, it may be NOT CONNECTED; netbird down failed: <reason>` | the client neither stopped nor went on for 3 minutes; the setting was not changed | look at `netbird status` and `systemctl status netbird`, then apply the state again: it connects a stopped client |
| `netbird <command> did not finish in <number> seconds` | the client hangs, often because the panel does not answer | check the panel, then `systemctl restart netbird` |
| `the client has no clear state after <number> seconds: <state>` | it is still connecting | check the way to the panel |
| `the client does not answer: <reason>` | the service is not running | look at `systemctl status netbird` |
| `the netbird client is not installed` | the package is missing | look at the state of the package |
| `the client uses the profile '<name>', only '<name>' is supported` | somebody made a second profile on the host | go back to the profile `default` |
| `cannot read <file> (<type>)` | the configuration of the client is missing or has another format | check the version of the client |
| `'<url>' is not a valid management URL` | wrong `management_url` | write `https://netbird.example.org` |
| `dns_resolver_address <value> is not valid; write for example 127.0.0.153:5053, not 127.0.0.1` | no address with a port, or `127.0.0.1`, whose port 53 NetBird would redirect to itself | write `127.0.0.153:5053` |
| `the port <number> is not valid` | wrong `wireguard_port` | 1 to 65535 |

## Messages of `netbird.user_sync_authentik`

Only with Authentik. The messages are in the journal, not in the output of Salt:

```bash
journalctl -u netbird-user-sync-authentik.service -n 50 --no-pager
```

| Message | Meaning | What to do |
|---|---|---|
| `would block: <email> (<reason>)` | a run by hand without `--apply`. The timer really blocks, and the line begins with `blocked:` | nothing |
| `not found in Authentik` | a reason: no account with this e-mail. Capital letters do not matter | if it is wrong, make the e-mails equal, then unblock by hand |
| `deactivated in Authentik` | a reason | nothing |
| `not in any allowed group` | a reason | add the person to a group, then unblock by hand |
| `skipped, no email: <id>` | such a user is never blocked | check this user by hand |
| `ERROR, nothing was changed: <reason>` | the run stopped; the reason is in one of the next rows | see there |
| `<number> users would be blocked, MAX_BLOCK is <number>: <emails>` | more people at once than allowed | is Authentik in order? If it is right, raise `max_block` for a while |
| `Authentik returned no active users` | it looks broken, so nobody is blocked | check Authentik and the rights of the token |
| `no active Authentik user is in any of the allowed groups (<groups>), was a group renamed?` | the same for the groups | correct `allowed_groups` |
| `<request>: no answer (<reason>)` | NetBird or Authentik cannot be reached | people who left keep their access until this works again |
| `Authentik sent an unexpected answer` | another version of Authentik, another program, or the token may not see the groups | check the address and the rights of the token |
| `Authentik sent an unexpected next page` | unexpected answer | check the version of Authentik |
| `NetBird sent an unexpected answer` | unexpected answer | check the version of NetBird |
| `NetBird sent an unexpected user` | the same | the same |
| `ERROR, not blocked: <email> (<reason>): <error>` | this one failed, the others were still blocked | block the user by hand |
| `<variable> is not set` | the file `env` is not complete | apply the state again |
| `ALLOWED_GROUPS is not a JSON list of group names` | the file `env` was changed by hand | apply the state again |
| `MAX_BLOCK is not a number` | wrong `max_block` | write a number |

## Common problems

### The server behind the gateway does not answer

The route is right, but the connection times out. The server sees the address of the **gateway**, not yours, and
its firewall or whitelist does not know it.

Check from the gateway itself. If this fails too, it is the firewall of the server:

```bash
timeout 5 bash -c '</dev/tcp/198.51.100.75/443' && echo open || echo closed
```

Allow the public address of the gateway on the server, in the pillar of your firewall. A rule added by hand
disappears with the next run of a state that writes all rules.

A web server can also answer with 403: then its own whitelist does not have the gateway.

### It opens, but not through the tunnel

If your address is in the whitelist of the server, it also opens without the VPN. Look at the route as in the
[quickstart](quickstart.md#11-check-that-traffic-goes-through-the-tunnel).

If the route does not go to `wt0`, the device is not in the right group, no policy leads to the resource, or the
resource was skipped because of `keep_out`.

### A domain goes past the tunnel

For a domain resource the client learns the addresses only when the device asks for the domain through its DNS.

- A program that already knows the address from its own cache can go past the tunnel until the first new DNS
  request. Restart it.
- A browser with its own encrypted DNS may never ask the client. Switch that off in the browser. **Not
  verified.**
- In a test on Windows with 12 domains the 6 that resolve at all went through the tunnel on the first request.

Where this must never happen, use addresses instead of domains.

### A test run still uses the old script or token

With `test=true` Salt writes no files, so the plan runs the script and the token that are on the host. After a
change of the token or an update of the formula put the files there first:

```bash
salt-ssh 'panel.example.org' state.apply netbird.panel "exclude=[{'id': 'netbird_panel_apply'}]"
```

### VPN users reach every port of the gateway

This is how NetBird works, `ufw` does not help. Disable the policy `Default`, see
[security](security.md#netbird-rules-on-a-gateway-come-before-ufw).

### The panel is down

Tunnels that are connected directly go on working. New logins, new devices and changes do not.

```bash
cd /root/netbird
docker compose ps
docker compose logs --since 10m netbird-server
```

Applying `netbird.server` starts containers that are stopped. If the containers run and the panel does not answer
from outside, check the firewall and DNS.

### Login through the identity provider fails

- `Internal Server Error` after the login, and `invalid_request` in the log of the server: in Authentik the
  provider needs the grant type `authorization_code`.
- The login succeeds, but the person sees nothing: they wait for approval, *Team → Users → Approve*.
- Logging out does not return to NetBird: the logout URL is missing in the provider.
- The provider is down: log in with the local administrator.
