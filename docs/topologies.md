# Topologies

Where to put the panel and the gateways, how to send all traffic through a chosen server, and how to give
clients your own DNS.

Marks as in [operations](operations.md#how-to-read-the-marks): without a mark it ran on a test installation.
**Tried in containers only** means NetBird 0.85.1 with Linux clients in a local lab. Windows, macOS and phones
may behave differently.

**The formula cannot describe exit nodes and DNS servers yet.** Those two sections say what to do by hand in the
dashboard.

## Panel and gateway on separate servers

The recommended way.

| Server | Open from everywhere |
|---|---|
| panel | TCP 80 and 443, UDP 3478 |
| gateway | UDP 51820 |

- If the panel is down, connected tunnels go on working.
- The address of the panel does not have to be in the whitelists of your servers. Only the gateway does.
- Each can be upgraded alone, the panel first.

## A gateway beside another VPN

A NetBird gateway can run on a server that is an OpenVPN server already. Tried with four OpenVPN services on one
host.

- NetBird uses its own interface `wt0`, its own UDP port and its own address range. OpenVPN keeps its ports, its
  interfaces and its clients.
- `disable_dns: true` and `disable_client_routes: true` are the defaults of the formula. The host keeps its
  resolver and gets no routes from other gateways.
- `net.ipv4.ip_forward` is 1 for both.
- Both VPNs may go out with the same public address. Servers that allow it for OpenVPN then allow it for
  NetBird too.
- A person should not run both clients at the same time, if both have the same routes.
- Software that watches network interfaces may react to `wt0`. A local Kubernetes was seen to restart.
- If the host runs its own DNS server, read [port 53 on a gateway](#port-53-on-a-gateway-is-taken).

## Panel and gateway on one server

**Tried in containers only.** It works: the ports do not collide, and traffic goes on while the panel process
hangs.

Open from everywhere: TCP 80 and 443, UDP 3478 and 51820.

What you pay for it:

- One server down means everything down: no panel, no gateway, no new logins.
- NetBird accepts everything from `wt0` before your firewall is asked, see
  [security](security.md#netbird-rules-on-a-gateway-come-before-ufw). Here this is the host with the API token and
  the database. Disable the policy `Default` before you register the gateway.
- The address of this server must be in `keep_out`, or a resource could lead the panel into its own tunnel.
- The address of the panel is now in the whitelists of your servers.
- An upgrade of one part disturbs the other.

Acceptable for a trial or a small team that can be without VPN for an hour. Not for a company that reaches its
servers only this way.

## Several gateways for one network

Give all gateways the same group and name the group in the router:

```yaml
netbird:
  panel:
    groups:
      gateways: {}
    networks:
      servers:
        routers:
          - peer_groups: [gateways]
```

Every gateway registered with a setup key of this group then serves the network. **Tried in containers only**, with
two gateways.

**How a client chooses.** In this order: the gateway is connected; the lower `metric`; a direct connection before a
relayed one; the lower latency. A lower latency alone must be better by at least 20 ms and 20 %, and the client
stays with a gateway for at least 30 seconds, so that it does not jump back and forth. Each client chooses for
itself: two people may use different gateways at the same time.

All gateways of one group have the same `metric`. For a fixed order list them one by one with `peer` and different
`metric`.

**How long a failure lasts:**

| What happens to the gateway in use | Without access |
|---|---|
| `netbird down`, a planned stop | about 6 seconds |
| the server disappears at once | about 37 seconds |
| only the NetBird process crashes | not noticed, the kernel went on forwarding |

After a failure the client stays with the new gateway.

**What to think of:**

- Servers see the address of the gateway in use. **Every** gateway must be in the firewalls and whitelists, or
  access depends on chance.
- All gateways belong in `keep_out`.
- Connections that are open break at the switch, because the server suddenly sees another address. SSH sessions,
  downloads and database connections must be started again.
- Give the setup key of the group a short lifetime: everybody who has it can become a gateway.
- For maintenance run `netbird down` first. Waiting for the failure takes six times longer.

## Different gateways for different networks

Give each network its own group of gateways:

```yaml
netbird:
  panel:
    groups:
      gateways-a: {}
      gateways-b: {}
    networks:
      project-a:
        routers:
          - peer_groups: [gateways-a]
      project-b:
        routers:
          - peer_groups: [gateways-b]
```

Then only the gateways of a project need to be in its whitelists. A resource name must still be unique in the whole
panel. **Tried in containers only.**

## Many resources for one person

A client lists every resource that its person may use. On a phone (iPhone, seen once) the page with more than 600
resources was hardly usable; whether the tunnel itself is slower is **not known**. To keep the list short: give a
person only the groups that are needed, and use one network instead of many single addresses where the whole range is
yours.

## Exit nodes: all traffic through one server

An exit node is a gateway for the whole internet. A person chooses it in the client, and every site sees the address
of that server. **Everything in this section was tried in containers only.**

### How NetBird describes it

With an entry in *Network Routes* (`/api/routes`), not with a resource:

| Field | Value |
|---|---|
| network | `0.0.0.0/0`. NetBird adds `::/0` by itself |
| routing peer | the server |
| distribution groups | who may choose it |
| masquerade | on |
| auto apply | **off** (`skip_auto_apply: true`) |

With `netbird.panel`:

```yaml
netbird:
  panel:
    exit_nodes:
      internet-gw1:
        peer: gw1.example.org
        groups: [vpn-users]
        shared_with_networks: true   # only if gw1 is also a gateway of networks
```

Also needed: a policy from the group of the people to the gateway. Without any policy the client does not offer the
exit node. One for ICMP was enough, and then **all** traffic through it was allowed.

Do **not** make a network resource `0.0.0.0/0`. The panel accepts it, but every client with access then uses it at
once, without being asked. `netbird.panel` refuses such a resource, and also any IPv4 network shorter than
`limits:min_prefix` (default `/8`), because `0.0.0.0/1` with `128.0.0.0/1` does the same.

### How a person chooses

In the menu of the client, or:

```bash
netbird networks list
netbird networks select -a <name>
netbird networks deselect <name>
```

Without `-a` the other networks are deselected too.

- Only one exit node is active. Choosing another one switches the first one off.
- The choice is remembered after a restart of the client.
- With `auto apply` on, and nothing chosen, the client takes the first one in alphabetical order.

### Risks

| Risk | What happens | What to do |
|---|---|---|
| The person forgets to switch, or uses the wrong node | the site sees the wrong address; nothing warns | check the address on a page that shows it, before logging in |
| The client is off or still starting | traffic goes **directly**, with the person's own address | connect first, then open the browser |
| An administrator disables or deletes the exit node | every client that uses it goes **directly** after about a second, without a warning | announce it; never delete a node that is in use |
| The server fails | IPv4 and IPv6 **stop**; nothing went directly for 60 seconds | choose another node |
| IPv6 | works only with `ipv6_forwarding: true` and IPv6 on the server. Otherwise IPv6 stops, but does not go directly | switch it on, or expect that sites fall back to IPv4 |
| DNS | without a DNS server in NetBird the provider of the person still **sees every name** that is looked up | add a [DNS server](#dns-for-clients) |
| The node opens more than the internet | people also reach the **private networks** behind the server, and every server that has the address of the node in its whitelist | use separate servers for exit nodes, and put their addresses into no whitelist |

In short: the exit node **fails open** when an administrator disables or deletes it (people go out directly
and nobody notices), and **fails closed** when the server dies (traffic stops). Take the first case seriously: the
formula therefore deletes an exit node only through `absent`, and warns when one is switched off.

The protection against a failed server is a property of the routes, not a promise of NetBird. How Windows, macOS and
phones behave is **not verified**.

### Only IPv4 on the way out

If the server has IPv6 and forwards it, sites that have IPv6 see the **IPv6 address of the server**. A whitelist with its
IPv4 address then does not match. To let out IPv4 only, refuse IPv6 on the server, in the firewall of the host:

```text
-I ufw6-before-forward -i wt0 -j REJECT --reject-with icmp6-no-route
-I ufw6-before-forward -i wt0 -p tcp -j REJECT --reject-with tcp-reset
```

(for ufw in the filter table of `/etc/ufw/before6.rules`; the formula does not manage the firewall.) The IPv6 of the
client still goes into the tunnel, so its own address does not leak. The refusal comes at once and the browser takes
IPv4. Tried in containers: an IPv6-only request failed in a millisecond, a site with both answered over IPv4 and saw
the IPv4 address of the server. Do not drop the packets silently, the browser would wait. Do not switch IPv6 off
in the client: whether its own IPv6 then goes out directly is not verified.

### An exit node on a gateway of networks

Sometimes the exit node must be a server that is already a gateway of networks, for example because sites already
know its address. It works, but there is a price, in plain words:

> Whoever switches on such an exit node reaches **every server that has the address of this gateway in its
> whitelist, and every network resource of this gateway**, whatever groups and policies say.

A VPN that sends all traffic of a person through a server with a whitelisted address has the same property. It is
no step back from such a setup, but also no gain.

What keeps the groups apart, and what does not (tried in containers, real NetBird 0.85.1):

| Means | Result |
|---|---|
| Access control groups of the route (`access_control_groups` of `/api/routes`) | **does not help**: they choose *who* may use the exit node, not *where* the traffic goes. The destination is always the whole internet |
| A second public address on the server, used only for the exit node: the exit node with `masquerade: false`, and a rule of the host that translates the NetBird range to the second address | servers that whitelist only the first address are **closed** to the exit node. Sites see the second address. Network resources keep the first address, because NetBird translates their traffic before the host does |
| The same, for a server that is also a **resource** of this gateway | **does not help**: NetBird translates by destination, so traffic of the exit node to a resource leaves with the first address. A person without a policy for that resource reached it |

So the second address keeps whitelisted servers apart only if they are no resource of the same gateway. Its cost: one
more IPv4 (and IPv6) address per server, one translation rule per address family in the host firewall, and for IPv6
a forwarding rule for `wt0` (NetBird added one for IPv4 only). Without the translation rule traffic of the exit node
gets no answer, because the NetBird range is not routed back.

Whether ufw on a real server needs more than that is **not verified**.

## DNS for clients

Clients can use a DNS server on a gateway, as with OpenVPN. **Everything in this section was tried in containers
only.**

### How it works

In the dashboard: *DNS → Nameservers*. An entry has one to three servers (address and port), the groups that get it,
and either no domains (the server answers everything) or a list of domains (only these go there).

- The client runs its own small resolver and writes it into the system. It sends the questions to the servers of the
  entry.
- If the server is the NetBird address of a gateway, the questions go through the tunnel, also with an exit node. The
  provider saw none of them.
- The gateway sees the NetBird address of the client, not a masqueraded one.

### What you must prepare

1. A DNS server on the gateway that accepts the address range of NetBird, and `dns_resolver_address` for the client of
   the gateway, see [port 53](#port-53-on-a-gateway-is-taken). Example for unbound:

   ```text
   server:
     interface: 0.0.0.0
     access-control: 100.64.0.0/10 allow
   ```

2. A policy from the users to the gateways for UDP **and** TCP of this port. Without it every question waits 4
   seconds and fails.
3. `ufw` needs no rule: NetBird accepts `wt0` before it. Do not open the port to the internet.
4. An entry with **two** gateways. In pillar, for `netbird.panel`:

   ```yaml
   netbird:
     panel:
       nameservers:
         gateways:
           servers:
             - {peer: gw1.example.org}
             - {peer: gw2.example.org}
           groups: [vpn-users]
   ```

   The formula reads the NetBird addresses of the gateways from the panel. It warns if an entry for every name has
   only one server. It does **not** check points 1 and 2: do them first and ask the server from a client
   (`dig @<NetBird address of the gateway> example.org`, not verified), then add the entry.

The way back is `enabled: false` in the entry, then `netbird.panel` again. That the clients then return to
their own DNS servers is not verified.

### Port 53 on a gateway is taken

The NetBird client takes port 53 of its own address, also with `disable_dns: true`. Who starts first wins:

| First | Result |
|---|---|
| your DNS server on `0.0.0.0:53` | it works, and NetBird takes another port |
| NetBird | your DNS server does not start: `address already in use`. The host itself may lose its DNS |

So a host that works today can fail after a reboot. Give the client another address for its own DNS server; then it
does not matter who starts first (tried in containers, also after a restart):

```yaml
netbird:
  gateway:
    dns_resolver_address: 127.0.0.153:5053
```

People reach your DNS server on port 53 of the NetBird address of the gateway. Do **not** write `127.0.0.1`: NetBird
redirects port 53 of the address it is given to itself, and that is where the host asks its own DNS server. The formula
refuses it.

### When the gateway fails

| Servers in the entry | What happens |
|---|---|
| one | the client has **no DNS at all**. It does not go back to the server of the provider |
| two | the second one answers, without a noticeable delay |

With an entry only for certain domains, all other names still go to the provider.

### Domain resources

With `routing_peer_dns_resolution_enabled` (on in a new panel) the **gateway** looks up the address of a domain
resource, with the resolver of its own host. The client gets this address and the route to it. The provider did not
see the question. When one of two gateways failed, the other one took over.

### Not verified

- A browser with its own encrypted DNS. It may ask its own server and miss both the DNS server and the domain
  resources.
- Windows, macOS and phones.
