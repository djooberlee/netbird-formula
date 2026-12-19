# Rules for contributors and coding agents

`netbird-formula` is a Salt formula for a self-hosted NetBird VPN: panel server, gateways,
panel objects through the REST API, and blocking of users removed in the identity provider.

## Read first

1. `docs/internals/SPEC.md`: what must be built (requirements `REQ-*`).
2. `docs/internals/DESIGN.md`: how.
3. `docs/internals/ACCEPTANCE.md`: assumptions to verify, the test list, checks on a test instance.

## How to work here

- **Specification, then test, then code.** For a change of behaviour: edit `docs/internals/SPEC.md`,
  write or change the test, see it fail, then write the code. Every `REQ-*` has a test that
  names it; the mapping is kept in `docs/internals/ACCEPTANCE.md`.
- A new or changed pillar key, default or message also changes `docs/pillar.md` or
  `docs/troubleshooting.md`; a test compares them with the code. In the documents mark a command that
  nobody has run as "not verified".
- Scripts use the Python standard library only and must run on Python 3.8.
- Before every commit `make check LEAK_PATTERNS=<file>` must pass: tests (local Python and 3.8),
  linters, coverage, leak check. `make help` lists the single targets. Needs Docker.
- Tests never touch a real panel: HTTP goes to the fakes in `tests/`.
- Do not add features that the specification does not ask for.
- Commit messages: Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`,
  `chore:`).

## This repository is public

Nothing about a real installation belongs here: no host names, domains, IP addresses,
people, company or customer names, tokens, keys, or paths of a private repository. Examples
use `example.org` and the documentation address ranges (`192.0.2.0/24`, `198.51.100.0/24`).
Notes about real installations live outside this repository.

`make leak-check LEAK_PATTERNS=<file>` searches for such words. The file holds your own list, one
extended regular expression per line; keep it outside this repository. Commit messages are not
searched: read them yourself.

## Safety

`netbird_apply.py` can remove VPN access for everyone. Never weaken a guard (`REQ-P-10` to
`REQ-P-28`) to make a test or a run pass. Never print a secret, also not in an error message.
