# Nothing is applied by `netbird` alone. Apply the state that the host needs:
#
#   netbird.server     the panel: Docker Compose with Traefik, dashboard and server
#   netbird.panel      objects of the panel: groups, networks, resources, policies, settings
#   netbird.user_sync  timer that blocks users who lost access in Authentik
#   netbird.gateway    the NetBird client as a routing peer
#
# See docs/SPEC.md and pillar.example.
