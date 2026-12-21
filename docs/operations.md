# Operations

## How to read the marks

Commands without a mark were run on a test installation with NetBird 0.85.1. Other marks:

- **Tried in containers only**: run with the real NetBird 0.85.1 in local containers, not on a server.
- **Not verified**: nobody has run this yet. Try it on a test installation first.

The examples use `panel.example.org`, `gw1.example.org`, the directory `/root/netbird` and the Compose
project `netbird`.

## Before every change

```bash
salt-ssh 'panel.example.org' state.apply netbird.panel test=true
```

Read the list of deletions before you apply. The same works for the other states.

## Adopt an existing installation

For a panel that was installed with `getting-started.sh` of NetBird (combined server with Traefik) and for
gateways that are registered already. The database, the devices and their addresses stay.

**1. Take the three secrets from the existing file. Do not generate new ones.** With another
`store_encryption_key` the panel starts, but it cannot use its own database.

On the panel host. The command **prints secrets**, so do not run it where the output is recorded (**not
verified** in this form):

```bash
grep -E 'authSecret|sessionCookieEncryptionKey|encryptionKey' /root/netbird/config.yaml
```

| In `config.yaml` | In the pillar, under `netbird:server:secrets` |
|---|---|
| `authSecret` | `auth_secret` |
| `auth.sessionCookieEncryptionKey` | `session_cookie_encryption_key` |
| `store.encryptionKey` | `store_encryption_key` |

**2. Describe what is there.** `dir` is the existing directory. `compose_project` is the first part of the
volume names; `docker volume ls` shows for example `netbird_netbird_data`, then it is `netbird`. Set the
versions that run now, not newer ones. If the old file says `latest`, the dashboard shows the version of the
server. Use the address for Let's Encrypt that is in the old Compose file, otherwise one more line changes.

**3. Make a [backup](#back-up-the-panel-database).**

**4. Look at the first test run.**

```bash
salt-ssh 'panel.example.org' state.apply netbird.server test=true
```

| File | What it must show |
|---|---|
| `config.yaml` | **no change at all**. If it would change, stop: a secret, the domain, a port or the log level in the pillar differs from the file. The difference is not shown, because the file holds secrets |
| `dashboard.env` | no change |
| `docker-compose.yml` | only the line `name:` and the versions of the images. Comments and empty lines may differ |

**5. Apply.** The containers are created anew with the same volumes. On the test installation this took 16
seconds.

**6. Gateways.** Set `management_url`, `version` and the three settings as they are now. The test run may
show the package hold, the sysctl file and the script. On the very first run it cannot say more than that the
client will be installed, then registered if it is not yet; a registered client is never registered again.
Compare the settings before you apply: if one differs, the users are disconnected for some seconds, with
hundreds of resources for one to three minutes.

**7. Objects in the panel.** The first run of `netbird.panel` leaves everything alone that was made by hand. For
objects of the same name see [take over an existing object](#take-over-an-existing-object).

## Add a gateway

1. Allow the address of the new gateway in the firewalls and whitelists of the servers behind it, and open
   UDP 51820 on the gateway. Do this first: people who get the route before lose the access.
2. Add its public address to `netbird:panel:keep_out` and apply `netbird.panel`.
3. Create a [setup key](quickstart.md#8-create-a-setup-key-for-the-gateway) with the group of the gateways, if
   the old one has expired.
4. Give the host the pillar `netbird:gateway` and apply `netbird.gateway`, first with `test=true`.

With `peer_groups` in the router nothing else is needed. With `peer` add a second router with the name of
the new device.

How clients choose between several gateways, and how long a failure lasts:
[topologies](topologies.md#several-gateways-for-one-network).

## Remove a gateway

Make sure that another gateway serves its networks, otherwise their resources stop working.

1. Remove `netbird.gateway` and its pillar from the host in your Salt tree. Otherwise the next apply registers
   it again.
2. If the pillar names it as `peer` in a router, remove that router and apply `netbird.panel`.
3. On the gateway (**tried in containers only**). The first command removes the device from the panel and
   ends the connection, so do not work through this gateway while you do it:

   ```bash
   netbird deregister
   ```

   ```bash
   apt-mark unhold netbird
   apt-get purge netbird
   ```

   If the host no longer exists, delete the device in the dashboard under *Peers*.
4. The package leaves the private key of the device in `/var/lib/netbird`. The formula leaves its script, the
   package source and `ip_forward`. Delete what you do not need (**not verified**):
   `/var/lib/netbird`, `/usr/local/lib/netbird-formula`, `/etc/apt/sources.list.d/netbird.list`,
   `/usr/share/keyrings/netbird-archive-keyring.gpg`.
5. Remove its address from `keep_out`, from the firewalls and from the whitelists of the servers.
6. Delete its setup key in the dashboard, if no other gateway uses it.

## Add and remove resources

Change the list in the pillar and apply `netbird.panel`. A resource that leaves the pillar is deleted.

- The name is the identity. A new name means: delete one, create one.
- A new address with the same name is an update.
- Moving a resource to another network deletes and creates it. Users lose it for a moment.
- To switch something off for a while use `enabled: false`.

The first run with many resources takes time: about 1400 objects took 77 seconds. Later runs send only the
differences.

## Take over an existing object

For a network, resource or policy that was made by hand and has the same name as in the pillar:

```yaml
netbird:
  panel:
    policies:
      Default:
        adopt: true
        enabled: false
```

The object is changed to match the pillar and gets the marker. After that `adopt` has no effect and may stay.

- A policy may leave out `rules` with `adopt: true`: its rule stays as it is.
- A resource can be taken over only in its own network.
- In a network that is taken over, routers that are not in the pillar are **deleted**. Resources without the
  marker stay.

## Delete an object

Removing a managed object from the pillar deletes it. For an object without the marker, and for every group,
use `absent`:

```yaml
netbird:
  panel:
    absent:
      networks: [old-network]
      policies: [old-policy]
      groups: [old-group]
```

A group can be deleted only when nothing uses it: no policy, resource, router, setup key or user. Deleting a
network deletes everything in it, also what was made by hand. Tried in containers only.

## Make a large deletion on purpose

By default a run may delete at most 25 objects and 20 % of one type. A bigger one is refused and nothing is
changed. This protects you when the pillar is empty by mistake. So first find out **why** so much would go.

If it is intended:

1. Set `netbird:panel:limits:allow_mass_delete: true`.
2. Run with `test=true` and read the list.
3. Apply.
4. Set it back to `false` at once.

The refusal was seen on the test installation, the deletion with `allow_mass_delete` in containers only.

## What may be changed by hand in the dashboard

| You change by hand | What the next run of `netbird.panel` does |
|---|---|
| address, groups, description or state of a managed resource | puts it back |
| name of a managed resource | deletes it and creates the right one |
| a policy with the marker | puts it back; posture checks stay |
| a second rule in a managed policy | stops with an error |
| a router in a managed network | deletes it, if it is not in the pillar |
| name of a managed network | deletes it with everything in it and creates it anew; the deletion limit may refuse |
| you remove the marker from a description | stops: the object is no longer known as managed |
| name of a group from the pillar | creates a new **empty** group with the old name and moves policies and resources to it: people lose access until they are added again |
| devices in a group | nothing, unless the group has the key `peers` in the pillar |
| users, approvals, setup keys, tokens, DNS, posture checks, identity providers | nothing: these are always yours |
| account settings | puts back only the keys listed under `settings` |
| your own networks, policies and groups with other names | nothing |
| your own resource in a managed network | nothing; but the network can no longer be removed through the pillar alone |

On the hosts:

| You change by hand | What the next run does |
|---|---|
| `docker-compose.yml`, `config.yaml`, `dashboard.env` | `netbird.server` writes them again and recreates the containers |
| a stopped container | `netbird.server` starts it |
| `netbird down` on a gateway | `netbird.gateway` connects it again |
| port or DNS settings of the client | `netbird.gateway` puts them back, with a short interruption |
| you unblock a user | `netbird.user_sync_authentik`, if used, blocks them again within a minute, if they still have no access in Authentik |

## Upgrade the panel

From 0.85.1 to 0.85.2 this was **tried in containers only**, without Traefik and the dashboard: groups, users and
tokens were still there.

1. Read the release notes of NetBird.
2. Make a [backup](#back-up-the-panel-database). It is the way back: do not count on an old version that can
   read a newer database.
3. Set the new versions under `netbird:server:images`. The dashboard has its own numbers. NetBird publishes no
   table of matching versions: take the last dashboard that was released before the next server version.
4. Apply `netbird.server`, first with `test=true`. The panel is away for some seconds.
5. Run `netbird.panel` with `test=true`. It must report no changes. Changes or errors here mean that the API
   has changed: do not apply.
6. If you have exit nodes, check them in *Network Routes* and choose one on a client: NetBird 0.85.1 describes them
   only through the older `/api/routes`, which a new version may change or drop. If an exit node is gone, its
   people go out directly with their own address, without a warning.

The templates follow the installer of NetBird 0.85.1. For a newer version compare them with its
`getting-started.sh`.

## Upgrade the gateway client

**Tried in containers only**, from 0.85.1 to 0.85.2 and back. The identity and the address stayed.

Set `netbird:gateway:version` and apply `netbird.gateway`. The package restarts the service: users of this
gateway lose it for some seconds. With several gateways do one at a time. Upgrade the panel first.

## Change the gateway settings

A running client ignores new settings, so the state runs `netbird down` and `netbird up`. **Everybody who uses
this gateway is disconnected for some seconds**, also your own SSH session, if it goes through the gateway. The
script goes on without it. Tried in containers only.

This happens only if `wireguard_port`, `disable_dns`, `dns_resolver_address` or `disable_client_routes` differs. `test=true` shows it
before: `would change wireguard_port: 51820 -> 51999`. Open a new port in the firewall first.

If the client does not come back, the state says `the gateway is NOT CONNECTED`. Run `netbird up` on the host.

## Replace the API token

By hand, at least once a year. The state warns 30 days before:
`WARNING: the API token expires in <number> days.`

1. In the dashboard create a second token for the same service user. Both work at the same time.
2. Put it into the secret store.
3. Apply `netbird.panel` and, if you use it, `netbird.user_sync_authentik`: both hold the token.
4. Check: `test=true` of `netbird.panel` reports `The panel matches the pillar`, and the timer has no errors:

   ```bash
   systemctl is-failed netbird-user-sync-authentik.service
   ```

   `inactive` is good, `failed` is not.
5. Delete the old token in the dashboard.

If the old token has expired already, `test=true` fails until the new one is on the host. Put the files there
first:

```bash
salt-ssh 'panel.example.org' state.apply netbird.panel "exclude=[{'id': 'netbird_panel_apply'}]"
```

The two tokens side by side were tried in containers only.

## Replace the setup key of a gateway

Create a new key in the dashboard, put it into the secret store, delete the old one. Nothing happens on the
gateways: a registered client does not need the key (tried in containers only). It is used the next time a
host must be registered.

## What makes up a panel

| Part | Where | If it is lost |
|---|---|---|
| database | Docker volume `netbird_netbird_data`: `store.db`, `idp.db`, `events.db`, `access_logs.db` | users, devices, keys, tokens and everything made by hand are gone; every device must register again |
| three secrets | your secret store, and `config.yaml` on the host | without `store_encryption_key` the database is useless |
| `docker-compose.yml`, `config.yaml`, `dashboard.env` | written by the formula from the pillar | apply `netbird.server` |
| certificate | Docker volume `netbird_netbird_traefik_letsencrypt` | Let's Encrypt issues a new one |
| groups, networks, resources, policies | database, and the pillar | `netbird.panel` creates them again, but the groups are empty |

So a backup needs two things: the volume `netbird_netbird_data` and the three secrets.

## Back up the panel database

The formula makes no backup. These commands are by hand, or for your own backup job. **Tried in containers
only.**

The server is stopped for the copy, so that the files match each other. The panel is away for some seconds;
established direct tunnels stay.

On the panel host:

```bash
mkdir -m 700 -p /root/netbird-backup
cd /root/netbird
docker compose stop netbird-server
docker run --rm -v netbird_netbird_data:/data:ro -v /root/netbird-backup:/backup alpine:3 \
  tar -czf /backup/netbird_data.tar.gz -C /data .
docker compose start netbird-server
```

The next copy overwrites this file. Move the archive to another machine: it is as sensitive as the panel.

**Check:** the archive lists `store.db` and `idp.db`, and the panel answers again:

```bash
tar -tzf /root/netbird-backup/netbird_data.tar.gz
curl -s https://netbird.example.org/api/instance
```

## Restore the panel database

**Tried in containers only.** This throws away everything that is in the panel now. Make a copy of the present
state first, under another name.

```bash
cd /root/netbird
docker compose stop netbird-server
```

Empty the volume. Read the name twice:

```bash
docker run --rm -v netbird_netbird_data:/data alpine:3 find /data -mindepth 1 -delete
```

```bash
docker run --rm -v netbird_netbird_data:/data -v /root/netbird-backup:/backup:ro alpine:3 \
  tar -xzf /backup/netbird_data.tar.gz -C /data
docker compose start netbird-server
```

**Check:** log in, then run `netbird.panel` with `test=true`. It shows what has changed in the pillar since the
backup. Devices that were added after the backup must register again. Check the users too: somebody who was
blocked after the backup is not blocked now.

If the panel answers but every token gets status 401, `store_encryption_key` does not belong to this database.

## Move the panel to another host

Also the way back after the loss of the server: then start with step 3 and the last backup. The copy of the
database into a new volume was **tried in containers only**, the whole move is **not verified**.

1. Some time before, lower the TTL of the DNS record. Prepare the new host: Docker, open ports, its pillar
   with the **same** secrets and the same `compose_project`. Put its address into `keep_out` beside the old one.
2. On the old host stop the panel, so that the database no longer changes, and make the
   [backup](#back-up-the-panel-database) without starting it again:

   ```bash
   cd /root/netbird && docker compose stop
   ```

   If `netbird.user_sync_authentik` is used there, stop its timer too:

   ```bash
   systemctl disable --now netbird-user-sync-authentik.timer
   ```

3. On the new host create the volume and fill it **before** the first apply. Otherwise the panel starts empty,
   and anybody can create its first administrator:

   ```bash
   docker volume create netbird_netbird_data
   docker run --rm -v netbird_netbird_data:/data -v /root/netbird-backup:/backup:ro alpine:3 \
     tar -xzf /backup/netbird_data.tar.gz -C /data
   ```

4. Change the DNS record and wait until it shows the new address. Not earlier than now, and not later:
   `netbird.server` ends with a check of the public name, and with the old record it would ask the old host.
   Let's Encrypt needs the record too.
5. Apply `netbird.server` on the new host, then `netbird.panel` with `test=true`, then without, then
   `netbird.user_sync_authentik`, if you use it.
6. **Check:** `https://netbird.example.org/api/instance` answers `{"setup_required":false}`, your old login works,
   and the gateways show `Management: Connected`. The clients know the panel only by its name, so they should
   find the new host by themselves.
7. Remove the states from the old host. Keep its volume until you are sure, then delete it. Remove the old
   address from `keep_out`.

Without any backup: apply `netbird.server` on an empty volume and follow the
[quickstart](quickstart.md#4-create-the-first-administrator-at-once) from step 4. The pillar brings back
networks, resources and policies. Users and group members are gone, and every gateway must be registered again
with a new setup key.

## Run `netbird.panel` on a schedule

The formula has no scheduler. Let the tool that runs your Salt jobs apply it, for example once a day:

```bash
salt-ssh 'panel.example.org' state.apply netbird.panel
```

A server that is added to the pillar then appears in the VPN without a manual step. A failed run must reach a
person: the deletion limit and an expired token show only there.

If another job applies your firewall state, the rules for the panel and the gateways must be in **its** pillar. A
rule added by hand lives only until the next run.

## What to monitor

Nothing is built in. Worth watching:

| What | How |
|---|---|
| the panel answers | `https://netbird.example.org/api/instance` gives status 200 |
| the certificate | days until it expires |
| the gateway is connected | `netbird status` on the gateway shows `Management: Connected` |
| the timer of `netbird.user_sync_authentik`, if used | `systemctl is-failed netbird-user-sync-authentik.service` |
| the result of the scheduled run | the failed state, and `WARNING` in its comment |
| the age of the last backup | your backup tool |
