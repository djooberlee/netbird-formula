# Security

## What the API token can do

The token in `netbird:panel:token` belongs to a service user with the role admin. Whoever has it controls the
VPN: access rules, users, devices, setup keys, settings. There is no narrower role for the work of
`netbird.panel`.

Where it is:

| Place | Protection |
|---|---|
| your secret store | yours |
| `<dir>/panel/token` on the panel host | mode 600, root |
| `<dir>/user_sync_authentik/env` on the panel host, only with that state | mode 600, root |

The scripts read it from these files only. It is not on a command line, not in the output of Salt and not
in an error message. They do not follow redirects, because a redirect would carry the token to another
address. Use `https://` in `url`: with `http://` the token is sent in the clear.

If the token leaks: delete it in the dashboard first, then
[replace it](operations.md#replace-the-api-token).

The Authentik token is also in `<dir>/user_sync_authentik/env`. Give it only the right to view users and
groups.

## The secrets of the panel

`<dir>/config.yaml` (mode 600) holds the three secrets. Salt does not show the differences of this file.

`store_encryption_key` belongs to the database. An archive of the database is as sensitive as the panel:
store both, but not in the same place.

## The setup key

Anybody with a valid setup key can register a device, and it gets the groups of the key at once. Give the
key a short lifetime. The formula needs it only for a registration, keeps it on the host only for that
moment and deletes the file also after a failure.

## The first minutes of a new panel

Until the first user exists, anybody who opens the panel can become its owner. Create the administrator
right after the installation.

## Disable the Default policy

A new panel lets every device reach every other device on all ports. With this policy your own rules limit
nothing between devices, and every user can reach every port of a gateway. Disable it as in the
[quickstart](quickstart.md#12-disable-the-default-policy).

## NetBird rules on a gateway come before ufw

NetBird puts its own rules at the front of the chains of the gateway:

```text
-A INPUT -i wt0 -j ACCEPT
-A FORWARD -i wt0 -j ACCEPT
```

Whatever comes out of the tunnel is accepted before `ufw` is asked. So `ufw` does **not** protect the
gateway from VPN users: also a port that `ufw` closes is reachable through the NetBird address of the
gateway. Only the policies in the panel limit them. `ufw` still protects the public address.

## Servers see the gateway, not the person

With `masquerade: true` a server behind the gateway sees the address of the gateway. Therefore:

- whoever allows the gateway in a firewall or a whitelist allows every VPN user whose policy leads there;
- the logs of the server do not show which person it was.

Decide in the policies who may reach what. The whitelist can no longer do it.

## People who leave

Deactivating an account in the identity provider ends the VPN access only when the session expires, by
default after 24 hours. With Authentik, `netbird.user_sync_authentik` shortens this to about a minute. With
another provider, and for local users and the owner, block the person by hand in the dashboard.

## The panel host

Traefik has the Docker socket (read-only mount), as in the upstream installation. Whoever takes over this
container can control Docker and so the host. Do not run other important services there.
