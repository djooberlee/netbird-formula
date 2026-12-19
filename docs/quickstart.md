# Quickstart

From an empty server to the first connected client. If NetBird is installed already, read
[Adopt an existing installation](operations.md#adopt-an-existing-installation) instead.

The examples use `panel.example.org` for the panel host, `gw1.example.org` for the gateway,
`netbird.example.org` for the address of the panel and `salt-ssh` to run the states. Commands
without a mark were run on a test installation. The others say **not verified** or
**tried in containers only**.

## What you need

| Host | Needs |
|---|---|
| panel | a DNS A record `netbird.example.org` that points directly to the host, not through an HTTP proxy such as Cloudflare: UDP would not pass |
| panel | open from everywhere: TCP 80 and 443, UDP 3478 |
| panel | Docker with the Compose plugin, Python 3.8 or newer |
| gateway | Debian or Ubuntu, Python 3.8 or newer, open from everywhere: UDP 51820 |

This guide puts the panel and the gateway on separate servers. Other ways, and what they cost, are in
[topologies](topologies.md).

You do **not** need Authentik or another identity provider. The panel has its own local users.

The formula opens no ports. Use your own firewall state, otherwise a later run of it may close them.

Docker on the panel host:

- With the default setting Docker writes its own firewall rules, and published ports are open even
  if `ufw` does not list them.
- With `"iptables": false` in `daemon.json` your firewall must open the ports, and it must also
  masquerade the network of the containers, or they have no internet.

## 1. Connect the formula to Salt

Add this repository to your Salt tree, for example as a submodule, and make two links:

```bash
git submodule add <URL of this repository> formulas/netbird-formula
ln -s ../formulas/netbird-formula/netbird salt/netbird
mkdir -p pillar/netbird
ln -s ../../formulas/netbird-formula/netbird/macros.jinja pillar/netbird/macros.jinja
```

The second link is needed because Salt looks for the imports of a pillar file only in the pillar tree.
The paths assume that `salt/` is in `file_roots` and `pillar/` in `pillar_roots`.

**Check:** both links must show a file.

```bash
ls salt/netbird/server.sls pillar/netbird/macros.jinja
```

**If it fails:** `No such file` means a wrong relative path in the link.

## 2. Generate the three panel secrets

```bash
openssl rand -base64 32
```

Run it three times (tried in containers only) and put the values into your secret store:
`auth_secret`, `session_cookie_encryption_key`, `store_encryption_key`.

**Check:** three different values of 44 characters.

Keep a second copy of `store_encryption_key`. Without it a backup of the database is useless.

## 3. Install the panel

Pillar of the panel host, all keys are in [pillar.md](pillar.md#netbirdserver):

```yaml
netbird:
  server:
    domain: netbird.example.org
    dir: /root/netbird
    letsencrypt_email: admin@example.org
    images:
      server: netbirdio/netbird-server:0.85.1
      dashboard: netbirdio/dashboard:v2.102.1
      traefik: traefik:v3.7.18
    secrets:
      auth_secret: <from the secret store>
      session_cookie_encryption_key: <from the secret store>
      store_encryption_key: <from the secret store>
```

```bash
salt-ssh 'panel.example.org' state.apply netbird.server test=true
salt-ssh 'panel.example.org' state.apply netbird.server
```

The state was tried on a host with an existing panel. On an empty host it is **not verified**; the
state ends with a check that the panel answers.

**Check:**

```bash
curl -s https://netbird.example.org/api/instance
```

A new panel answers `{"setup_required":true}`.

**If it fails:**

| What you see | What to do |
|---|---|
| `docker compose is not installed on this host ...` | install Docker with the Compose plugin |
| `https://... does not answer` | look at DNS, at ports 80 and 443, and at the log of Traefik: `cd /root/netbird && docker compose logs --tail 50 traefik` |
| the browser warns about the certificate | Let's Encrypt could not reach port 443 from outside |

## 4. Create the first administrator at once

Until the first user exists, **anybody** who opens `https://netbird.example.org` can become the owner
of the panel. Open it right after step 3, create the administrator and store the password.

Keep this local account later, when people log in through an identity provider. It is the way in when
the provider is down.

**Check:** `https://netbird.example.org/api/instance` now answers `{"setup_required":false}`.

**If it fails:** if the page shows a login instead of the setup and you have no account, somebody was
faster. Nothing of yours is in the panel yet: stop it and start again with an empty volume.

## 5. Connect an identity provider

Optional, and done by hand: the formula does not manage it. Without a provider the panel works with its own
local users. With one, any provider that speaks OpenID Connect can be used; only Authentik was tried.

1. In the provider create an application with the type OAuth2/OpenID Connect.
2. In the dashboard open *Settings → Identity Providers*, add the provider and enter the client id, the
   client secret and the issuer URL.
3. Copy the redirect URLs that the dashboard shows into the provider.

**Check:** log in with an account of the provider in a private browser window. A new person may wait for
approval: *Team → Users → Approve*.

**If it fails:** see [login through the identity provider](troubleshooting.md#login-through-the-identity-provider-fails).

## 6. Create a service user and its API token

In the dashboard: *Team → Service Users*, create a user, for example `salt`, with the role **Admin**.
Create an access token for it. The longest lifetime is 365 days. The token is shown once; put it into
your secret store. Write down when it expires.

**Check:** step 7 works with it.

**If it fails:** status 403 in step 7 means that the user is not an administrator.

## 7. Describe groups, a network and a policy

Add to the pillar of the panel host:

```yaml
netbird:
  panel:
    url: https://netbird.example.org
    token: <from the secret store>
    keep_out:
      - 192.0.2.10      # panel
      - 192.0.2.20      # gateway
    groups:
      gateways: {}
      vpn-users: {}
      res-servers: {}
    networks:
      servers:
        routers:
          - peer_groups: [gateways]
        resources:
          - name: app1.example.org
            address: 198.51.100.75
            groups: [res-servers]
    policies:
      vpn-users-to-servers:
        rules:
          - name: all
            action: accept
            bidirectional: false
            protocol: all
            sources: [vpn-users]
            destinations: [res-servers]
```

On the very first run the script is not on the host yet, so `test=true` cannot compare anything.
Install only the files first, then look at the plan:

```bash
salt-ssh 'panel.example.org' state.apply netbird.panel "exclude=[{'id': 'netbird_panel_apply'}]"
salt-ssh 'panel.example.org' state.apply netbird.panel test=true
```

The plan of this example is `create 7`: three groups, a network, a router, a resource and a policy.
Then apply it:

```bash
salt-ssh 'panel.example.org' state.apply netbird.panel
```

**Check:** run it again. The comment must be `The panel matches the pillar`.

**If it fails:** every message is explained in
[troubleshooting](troubleshooting.md#messages-of-netbirdpanel).

## 8. Create a setup key for the gateway

In the dashboard: *Setup Keys*, create a key with the auto-assigned group `gateways` from step 7. The key
is shown once; put it into your secret store.

A key with a short lifetime is enough: it is needed only to register a gateway.

**Check:** the key is in the list with the group `gateways`.

**If it fails:** the group is not offered: step 7 was not applied.

## 9. Install the gateway

Pillar of the gateway:

```yaml
netbird:
  gateway:
    management_url: https://netbird.example.org
    version: 0.85.1
    setup_key: <from the secret store>
```

```bash
salt-ssh 'gw1.example.org' state.apply netbird.gateway test=true
salt-ssh 'gw1.example.org' state.apply netbird.gateway
```

The registration of a new host was tried in containers only. An existing gateway was taken over on a
real host.

**Check** on the gateway:

```bash
netbird status
```

It must show `Management: Connected` and `Signal: Connected`. In the dashboard the gateway is under
*Peers*, in the group `gateways`.

**If it fails:**

| What you see | What to do |
|---|---|
| `the registration failed: ... setup key is invalid` | the key is expired, used up or wrong: create a new one |
| `the client belongs to ...` | the host is registered in another panel, see [troubleshooting](troubleshooting.md#messages-of-netbirdgateway) |
| the gateway is not in the group | the key had no auto-assigned group: add the group to the peer by hand |

## 10. Add a person to a group and connect a client

1. Without an identity provider create a local user for the person: *Team → Users* (**not verified**).
2. Install the client: <https://docs.netbird.io/get-started/install>.
3. Before the first login set the *Management URL* to `https://netbird.example.org`. The default is the
   cloud service of NetBird.
4. Log in.
5. In the dashboard open *Peers*, choose the device and add the group `vpn-users`.

Linux without a desktop (**not verified** with a login in the browser):

```bash
netbird up --management-url https://netbird.example.org
```

**Check:** `netbird status -d` on the client shows the gateway with `Status: Connected`.

**If it fails:** the login works but no servers appear: the device is not in the group, or no policy
leads from the group to the resources.

Do not run NetBird together with another VPN that has the same routes.

## 11. Check that traffic goes through the tunnel

That a server opens proves nothing: you may reach it directly. Look at the route.

Windows, PowerShell:

```powershell
Find-NetRoute -RemoteIPAddress 198.51.100.75 | Select-Object InterfaceAlias, DestinationPrefix
```

The interface must be `wt0`. Linux (**not verified**):

```bash
ip route get 198.51.100.75
```

**If it fails:** if the route is right but the server does not answer, the firewall of the server does
not allow the gateway. The server sees the address of the gateway, not yours. See
[troubleshooting](troubleshooting.md#the-server-behind-the-gateway-does-not-answer).

## 12. Disable the Default policy

A new panel has the policy `Default`: every device may reach every other device on all ports, the
gateways included. Switch it off when your own policy works:

```yaml
netbird:
  panel:
    policies:
      Default:
        adopt: true
        enabled: false
```

**Check:** from a client, a port of the gateway's NetBird address (`100.x.x.x`) no longer answers, and
the servers of step 7 still do.

**If it fails:** servers stop working too: your own policy did not cover them, only `Default` did.
Set `enabled: true`, apply, and look at the groups of the policy.

## Next steps

- Build the list of resources from your existing pillar: [macro](pillar.md#macro-resources_from_map).
- Run `netbird.panel` every day: [schedule](operations.md#run-netbirdpanel-on-a-schedule).
- Only with Authentik: block people who leave with
  [netbird.user_sync_authentik](states.md#netbirduser_sync_authentik).
- Make a [backup](operations.md#back-up-the-panel-database) before people depend on the VPN.
- A second gateway, an exit node or your own DNS: [topologies](topologies.md).
- Read [security](security.md).
