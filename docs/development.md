# Development

The rules for contributors are in [AGENTS.md](../AGENTS.md). This page shows how to work with the checks.

## Order of work

1. Change the specification: [internals/SPEC.md](internals/SPEC.md). Every requirement has a number `REQ-*`.
2. Write the test, with the number in its name, and see it fail.
3. Write the code.
4. Change the documents for users. A test fails if a pillar key or a message is missing there.
5. Keep the mapping of requirements to tests in [internals/ACCEPTANCE.md](internals/ACCEPTANCE.md).

How things are built is in [internals/DESIGN.md](internals/DESIGN.md).

## The checks

`make check` must pass before every commit. It needs Docker, Python 3.10 or newer and the internet. The
tools are kept outside the working copy.

```bash
make check LEAK_PATTERNS=/path/to/your/list
make help
```

| Target | What it does |
|---|---|
| `make test` | tests with your Python |
| `make test-py38` | the same tests with Python 3.8 in a container |
| `make lint` | `ruff` and `yamllint` |
| `make coverage` | fails if less than 95 % of the scripts is covered |
| `make leak-check` | searches for words that must not be published, see below |

To run them at the same time:

```bash
make -j4 --output-sync=target check LEAK_PATTERNS=/path/to/your/list
```

## Run one test

After `make test` the tools are in `~/.cache/netbird-formula/venv`:

```bash
~/.cache/netbird-formula/venv/bin/python -m pytest -q tests/unit/test_docs.py
~/.cache/netbird-formula/venv/bin/python -m pytest -q -k req_p_22
```

## The fake panel

The tests never talk to a real panel. `tests/fake_netbird.py` and `tests/fake_authentik.py` are small HTTP
servers in memory. They record every request, so a test can say "only `GET` requests were sent". States and
templates are rendered without Salt by `tests/render.py`.

If the real panel behaves differently from the fake, change the fake first and see a test fail.

## Another identity provider

`netbird.user_sync_authentik` speaks only the API of Authentik. A script for another provider would stand
beside it under its own name, with its own state, pillar key, directory and timer.

## Tests of the documents

`tests/unit/test_docs.py` compares the documents with the code:

- every pillar key that a state, a template or the validator knows is in [pillar.md](pillar.md), with the
  right default and the right "required", and no other key is there;
- every message of the scripts and states is in [troubleshooting.md](troubleshooting.md), and no message
  that does not exist;
- links between the documents lead somewhere.

Write the variable parts of a message as `<name>`.

## What must never get into this repository

Names, domains, addresses, people, tokens or paths of a real installation, also not in a commit message. Use
`example.org` and the addresses `192.0.2.0/24`, `198.51.100.0/24` and `203.0.113.0/24`.

`make leak-check` searches for the words of your own list, one regular expression per line. Keep the list
outside this repository. Without a list the check fails. Commit messages are not searched.
