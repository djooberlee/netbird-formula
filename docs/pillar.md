# Pillar reference

Everything is under the key `netbird`. A complete example is [pillar.example](../pillar.example).
A test compares this page with the code: every key is here, with the right default.

How to read the tables:

- *Required* means: the state fails without the key, if the section is used at all.
- *not managed* as the default means: the formula does not touch this value in the panel.
- `<name>` is a name that you choose. `[]` is an item of a list.

## Which sections a host needs

| State | Sections on that host |
|---|---|
| `netbird.server` | `server` |
| `netbird.panel` | `panel`, and `dir` from `server` |
| `netbird.user_sync_authentik` (only with Authentik) | `user_sync_authentik`, and `dir` from `server` |
| `netbird.gateway` | `gateway` |

## Secrets

The formula never creates a secret and never shows one. Take these values from your secret store:

| Key | What it is |
|---|---|
| `server:secrets:*` | three keys of the panel, see [quickstart](quickstart.md#2-generate-the-three-panel-secrets) |
| `gateway:setup_key` | setup key from the dashboard |
| `panel:token`, `user_sync_authentik:netbird_token` | API token of a service user with the role admin |
| `user_sync_authentik:authentik_token` | token of an Authentik user that may only view users and groups |

## `netbird:server`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `domain` | text | none | yes | `netbird.example.org` | Name of the panel, without `https://`. Needs a DNS record. |
| `dir` | path | none | yes | `/root/netbird` | Directory of the Compose project on the host. `netbird.panel` and `netbird.user_sync_authentik` put their files below it. |
| `compose_project` | text | `"netbird"` | no | `netbird` | Name of the Compose project. It is part of the volume names: with another name the panel starts with an empty database. |
| `letsencrypt_email` | text | none | yes | `admin@example.org` | Address for the certificate. |
| `images` | mapping | none | yes | see below | Versions of the three images. |
| `stun_port` | number | `3478` | no | `3478` | UDP port of STUN. |
| `docker_subnet` | network | `"172.30.0.0/24"` | no | `172.30.0.0/24` | Network of the containers. Its first address is the bridge. |
| `traefik_ip` | address | `"172.30.0.10"` | no | `172.30.0.10` | Address of Traefik in that network. The server trusts this proxy. |
| `log_level` | text | `"info"` | no | `debug` | Log level of the server. |
| `secrets` | mapping | none | yes | see below | Three keys of the panel. |

### `netbird:server:images`

An image needs a fixed version. `latest` and an image without a version are refused.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `server` | text | none | yes | `netbirdio/netbird-server:0.85.1` | Management, signal, relay and STUN in one image. |
| `dashboard` | text | none | yes | `netbirdio/dashboard:v2.102.1` | The dashboard has its own version numbers. |
| `traefik` | text | none | yes | `traefik:v3.7.18` | The proxy with the certificate. |

### `netbird:server:secrets`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `auth_secret` | text | none | yes | `<from the secret store>` | `authSecret` of `config.yaml`. |
| `session_cookie_encryption_key` | text | none | yes | `<from the secret store>` | `auth.sessionCookieEncryptionKey` of `config.yaml`. |
| `store_encryption_key` | text | none | yes | `<from the secret store>` | `store.encryptionKey` of `config.yaml`. It belongs to the database. With another key the panel starts, but refuses every token. |

## `netbird:gateway`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `management_url` | URL | none | yes | `https://netbird.example.org` | The panel. A client that belongs to another panel is never moved. |
| `version` | text | none | yes | `0.85.1` | Version of the package `netbird`. The package is held. `latest` is refused. |
| `setup_key` | text | none | yes | `<from the secret store>` | Used only while the host is not registered. |
| `wireguard_port` | number | `51820` | no | `51820` | UDP port of the gateway. Open it in your firewall. |
| `disable_dns` | true or false | `true` | no | `true` | The client leaves the resolver of the host alone. |
| `dns_resolver_address` | IPv4 address and port | not managed | no | `127.0.0.153:5053` | Where the client runs its own small DNS server. Set it if the host runs a DNS server, see [port 53](topologies.md#port-53-on-a-gateway-is-taken). Not `127.0.0.1`. |
| `disable_client_routes` | true or false | `true` | no | `true` | The gateway does not use the routes of other gateways. |
| `ipv6_forwarding` | true or false | `false` | no | `false` | Also switch on forwarding of IPv6. IPv4 forwarding is always on. |

A change of `wireguard_port`, `disable_dns`, `dns_resolver_address` or `disable_client_routes` disconnects the users of the
gateway for some seconds, see
[operations](operations.md#change-the-gateway-settings).

## `netbird:user_sync_authentik`

Optional, and the only section that has to do with Authentik. Leave it out if you use local users or another
identity provider: the script does not work with them.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `enabled` | true or false | `true` | no | `true` | `false` stops and disables the timer. The files stay on the host. |
| `netbird_url` | URL | none | yes | `https://netbird.example.org` | The panel. |
| `netbird_token` | text | none | yes | `<from the secret store>` | API token of a service user with the role admin. |
| `authentik_url` | URL | none | yes | `https://authentik.example.org` | Authentik. No other identity provider is supported. |
| `authentik_token` | text | none | yes | `<from the secret store>` | May only view users and groups. |
| `allowed_groups` | list of names | none | yes | `[DevOps, NetBird]` | Who is in none of these Authentik groups is blocked. |
| `max_block` | number | `3` | no | `3` | If more users than this would be blocked in one run, nobody is blocked and the run fails. |
| `interval` | systemd time | `"1min"` | no | `1min` | Time between two runs. |

## `netbird:panel`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `url` | URL | none | yes | `https://netbird.example.org` | The panel. |
| `token` | text | none | yes | `<from the secret store>` | API token of a service user with the role admin. |
| `managed_marker` | text | `"Managed by Salt"` | no | `Managed by Salt` | Text at the end of each description. It tells which objects belong to the formula. Do not change it later: the formula would no longer know its own objects. |
| `limits` | mapping | see below | no | see below | Limits for deletions. |
| `keep_out` | list of addresses | `[]` | no | `[192.0.2.10]` | IPv4 addresses that must never go into the tunnel: panel, gateways, identity provider. A resource that holds one of them is skipped. |
| `settings` | mapping | not managed | no | see below | Settings of the account. |
| `external_groups` | list of names | `[]` | no | `[DevOps]` | Groups that exist already, for example from the identity provider. They are used, never changed. |
| `groups` | mapping | none | yes | `{vpn-users: {}}` | Groups to create. May be `{}`. |
| `networks` | mapping | none | yes | see below | May be `{}`, but not while the panel still has managed networks. |
| `policies` | mapping | none | yes | see below | May be `{}`. |
| `nameservers` | mapping | empty | no | see below | DNS servers that the panel gives to the clients. |
| `exit_nodes` | mapping | empty | no | see below | Devices through which people may send all their traffic. |
| `absent` | mapping | empty | no | see below | Objects to delete by name. |

An unknown key is an error, so a typing mistake cannot pass.

Names have 1 to 255 printable characters and no space at the beginning or the end. They are
compared exactly: `VPN` and `vpn` are two names.

### `netbird:panel:limits`

If a limit is passed, nothing at all is changed. See
[a large deletion on purpose](operations.md#make-a-large-deletion-on-purpose).

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `max_delete` | number | `25` | no | `25` | Most objects to delete in one run, all types together. |
| `max_delete_percent` | 0 to 100 | `20` | no | `20` | Most managed objects of one type to delete, in percent. |
| `percent_min_objects` | number | `10` | no | `10` | The percentage is checked only if the panel has more managed objects of that type than this. |
| `allow_mass_delete` | true or false | `false` | no | `false` | `true` switches both limits off. Set it for one run only. |
| `token_warn_days` | number | `30` | no | `30` | Warn when the API token expires in fewer days. |
| `min_prefix` | 1 to 32 | `8` | no | `8` | A resource that is an IPv4 network with a shorter prefix is an error. `0.0.0.0/0` is always an error. It keeps a route for the whole internet out of the resources: every client of the groups would use it at once. |

### `netbird:panel:settings`

Only the keys that you list are managed. All others stay as they are in the panel. The descriptions
are those of NetBird 0.85.1. Only `peer_login_expiration`, `user_approval_required` and a few others
were tried with a real panel.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `peer_login_expiration_enabled` | true or false | not managed | no | `true` | People must log in again after some time. Not for devices registered with a setup key. |
| `peer_login_expiration` | seconds | not managed | no | `86400` | After this time. |
| `peer_inactivity_expiration_enabled` | true or false | not managed | no | `false` | People must log in again after a time without use. |
| `peer_inactivity_expiration` | seconds | not managed | no | `600` | After this time without use. |
| `regular_users_view_blocked` | true or false | not managed | no | `true` | Hide parts of the dashboard from regular users. |
| `groups_propagation_enabled` | true or false | not managed | no | `true` | Groups given to a user also reach the devices that the user already has. |
| `jwt_groups_enabled` | true or false | not managed | no | `false` | Take groups from the token of the identity provider. |
| `jwt_groups_claim_name` | text | not managed | no | `groups` | Name of the claim with the groups. |
| `jwt_allow_groups` | list of names | not managed | no | `[DevOps]` | Only people in these groups may use the panel. |
| `routing_peer_dns_resolution_enabled` | true or false | not managed | no | `true` | Gateways resolve the domains of domain resources. |
| `dns_domain` | text | not managed | no | `vpn.example.org` | Domain of the device names. |
| `network_range` | network | not managed | no | `100.64.0.0/16` | Addresses of the devices. |
| `network_range_v6` | network | not managed | no | `fd00:1234:5678::/64` | IPv6 addresses of the devices. |
| `peer_expose_enabled` | true or false | not managed | no | `false` | Devices may publish local services through the proxy. |
| `lazy_connection_enabled` | true or false | not managed | no | `false` | Connections are opened on first use. Experimental in NetBird. |
| `auto_update_version` | text | not managed | no | `disabled` | `latest`, `disabled` or a version for the clients. |
| `auto_update_always` | true or false | not managed | no | `false` | Clients update without asking. |
| `metrics_push_enabled` | true or false | not managed | no | `false` | Clients send metrics. |
| `peer_hostname_collision_rejected` | true or false | not managed | no | `false` | Refuse a second device with the same host name. |
| `pq_mlkem_mode` | text | not managed | no | `off` | Post-quantum keys: `off`, `permissive` or `strict`. |
| `agent_network_only` | true or false | not managed | no | `false` | Limit the dashboard to the part "Agent Network". Needs `dashboard_features:agent_network`. |
| `local_mfa_enabled` | true or false | not managed | no | `false` | Second factor for local users. |
| `dashboard_features` | mapping | not managed | no | see below | Parts of the dashboard. |
| `extra` | mapping | not managed | no | see below | More settings. |

Not accepted: the keys `embedded_idp_enabled` and `local_auth_disabled`, which the panel only
reports, and keys that hold ids of groups (`peer_expose_groups`, `ipv6_enabled_groups`,
`extra:network_traffic_logs_groups`).

YAML reads a bare `off` as false. Write `"off"` in quotes.

### `netbird:panel:settings:dashboard_features`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `agent_network` | true or false | not managed | no | `false` | Show the part "Agent Network". |

### `netbird:panel:settings:extra`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `user_approval_required` | true or false | not managed | no | `true` | A new person waits until an administrator approves them. |
| `peer_approval_enabled` | true or false | not managed | no | `false` | A new device waits for approval. NetBird marks it as "cloud only". |
| `network_traffic_logs_enabled` | true or false | not managed | no | `false` | Store traffic events. |
| `network_traffic_packet_counter_enabled` | true or false | not managed | no | `false` | Count packets in these events. |
| `user_email_mapping_enabled` | true or false | not managed | no | `false` | Show e-mail addresses in events. NetBird marks it as "cloud only". |

### `netbird:panel:groups:<name>`

A group without keys is written as `vpn-users: {}`. The formula creates it and then leaves its
members alone. A group that leaves the pillar is **not** deleted; use `absent`.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `peers` | list of names | not managed | no | `[laptop-1]` | The complete list of devices in the group. Devices not listed are removed from it. |

### `netbird:panel:networks:<name>`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `description` | text | `""` | no | `Servers` | The marker is added at its end. |
| `adopt` | true or false | `false` | no | `true` | Take over a network that was made by hand. |
| `routers` | list | empty | no | see below | All gateways of the network. A router that is not listed is deleted. |
| `resources` | list | empty | no | see below | Destinations in the network. |

### `netbird:panel:networks:<name>:routers[]`

A router needs either `peer` or `peer_groups`.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `peer_groups` | list of names | none | no, but one of the two | `[gateways]` | Every device in these groups is a gateway. Preferred: a new gateway needs no change here. |
| `peer` | name | none | no, but one of the two | `gw1.example.org` | One device. Until it is registered, the router is skipped. |
| `metric` | 1 to 9999 | `9999` | no | `100` | Priority. The lower number wins. |
| `masquerade` | true or false | `true` | no | `true` | Servers see the address of the gateway instead of the address of the user. |
| `enabled` | true or false | `true` | no | `true` | |

### `netbird:panel:networks:<name>:resources[]`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `name` | name | none | yes | `app1.example.org` | Unique in the whole panel, not only in the network. |
| `address` | text | none | yes | `198.51.100.75` | An IPv4 address, an IPv4 network such as `203.0.113.0/24`, or a lower-case domain, which may begin with `*.`. Unique in its network. |
| `groups` | list of names | none | yes | `[res-servers]` | Policies use these groups as destinations. |
| `enabled` | true or false | `true` | no | `true` | |
| `description` | text | `""` | no | `Build server` | The marker is added at its end. |
| `adopt` | true or false | `false` | no | `true` | Take over a resource that was made by hand in this network. |

### `netbird:panel:policies:<name>`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `description` | text | `""` | no | `People to servers` | The marker is added at its end. |
| `enabled` | true or false | `true` | no | `true` | |
| `adopt` | true or false | `false` | no | `true` | Take over a policy that was made by hand. |
| `rules` | list with one rule | none | no, if `adopt: true` is set | see below | Without it an adopted policy keeps its rule. |

### `netbird:panel:policies:<name>:rules[]`

NetBird 0.85 cannot store a second new rule in a policy, so there is exactly one.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `name` | name | none | yes | `all` | |
| `enabled` | true or false | `true` | no | `true` | |
| `action` | text | none | yes | `accept` | `accept` or `drop`. |
| `bidirectional` | true or false | none | yes | `false` | `true` also lets the destinations open connections to the sources. |
| `protocol` | text | none | yes | `tcp` | `all`, `tcp`, `udp`, `icmp` or `netbird-ssh`. |
| `sources` | list of names | none | yes | `[vpn-users]` | Groups that may connect. |
| `destinations` | list of names | none | yes | `[res-servers]` | Groups they may reach. |
| `ports` | list of numbers | all ports | no | `[22, 443]` | Not with `all` or `icmp`, not together with `port_ranges`. |
| `port_ranges` | list | all ports | no | `[{start: 8000, end: 8100}]` | Same limits as `ports`. |

### `netbird:panel:policies:<name>:rules[]:port_ranges[]`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `start` | 1 to 65535 | none | yes | `8000` | First port. |
| `end` | 1 to 65535 | none | yes | `8100` | Last port. |

### `netbird:panel:nameservers:<name>`

DNS servers for the clients, see [DNS for clients](topologies.md#dns-for-clients) for what the server
and the policies need. `<name>` has at most 40 characters.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `servers` | list | none | yes | see below | 1 to 3 servers. Use two: with one, its failure leaves the clients without DNS. |
| `groups` | list of names | none | yes | `[vpn-users]` | Devices of these groups get the servers. |
| `domains` | list of domains | `[]` | no | `[example.org]` | Only these domains and what is below them go to the servers. Empty means every name. No `*.`. |
| `search_domains` | true or false | `false` | no | `true` | `git` is also looked up as `git.example.org`. Needs `domains`. |
| `enabled` | true or false | `true` | no | `true` | |
| `description` | text | `""` | no | `DNS on the gateways` | The marker is added at its end. |
| `adopt` | true or false | `false` | no | `true` | Take over an entry that was made by hand. |

### `netbird:panel:nameservers:<name>:servers[]`

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `peer` | name | none | no, but `peer` or `ip` | `gw1.example.org` | Name of a device in the panel. Its NetBird address is read from there. While it is not registered, the whole entry is skipped and stays as it is. |
| `ip` | address | none | no, but `peer` or `ip` | `192.0.2.53` | IPv4 or IPv6 address of a server. |
| `port` | 1 to 65535 | `53` | no | `53` | Port of the DNS server. On a gateway see [port 53](topologies.md#port-53-on-a-gateway-is-taken). |

### `netbird:panel:exit_nodes:<name>`

All traffic of a person through one server, see [exit nodes](topologies.md#exit-nodes-all-traffic-through-one-server).
`<name>` is what people see in the client, at most 40 characters. Nobody is switched without choosing it.
An exit node that leaves the pillar is an error; delete it with `absent`.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `peer` | name | none | yes | `gw1.example.org` | Name of the device in the panel. While it is not registered, the entry is skipped and stays as it is. |
| `groups` | list of names | none | yes | `[vpn-users]` | Only people of these groups are offered it. They also need a policy to the device, any one will do. |
| `shared_with_networks` | true or false | `false` | no | `true` | Must be `true` if the device is also a gateway of a network. Its users then reach every resource of that gateway, [past the policies](topologies.md#an-exit-node-on-a-gateway-of-networks). |
| `enabled` | true or false | `true` | no | `true` | `false` sends people who use it out directly. |
| `description` | text | `""` | no | `Office address` | The marker is added at its end. |
| `adopt` | true or false | `false` | no | `true` | Take over an entry that was made by hand. |

### `netbird:panel:absent`

Objects listed here are deleted also when they were made by hand. A name that does not exist is
fine, so the entry may stay. A name cannot be in `absent` and in the pillar at the same time.

| Key | Type | Default | Required | Example | Meaning |
|---|---|---|---|---|---|
| `networks` | list of names | `[]` | no | `[old-network]` | With all resources and routers in them. |
| `policies` | list of names | `[]` | no | `[old-policy]` | |
| `groups` | list of names | `[]` | no | `[old-group]` | The only way to delete a group. |
| `nameservers` | list of names | `[]` | no | `[old-dns]` | |
| `exit_nodes` | list of names | `[]` | no | `[old-exit]` | The only way to delete an exit node. People who use it go out directly. |

## Macro `resources_from_map`

Turns a map `name: address` from your pillar into the list for `resources`. Salt looks for imports
of a pillar file only in the pillar tree, so link `netbird/macros.jinja` there, see
[quickstart](quickstart.md#1-connect-the-formula-to-salt).

```yaml
{% from 'netbird/macros.jinja' import resources_from_map %}
{% import_yaml 'servers.sls' as servers %}

        resources: {{ resources_from_map(servers, ['res-servers']) }}
```

If several names have the same address, the first in alphabetical order becomes the name and the
others go into the description. The values may also be domains.
