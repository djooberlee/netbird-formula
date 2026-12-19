SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c

PYTHON ?= python3
DOCKER ?= docker
# Outside the working copy; renewed when the list of tools changes.
VENV ?= $(or $(XDG_CACHE_HOME),$(HOME)/.cache)/netbird-formula/venv
COVERAGE_MIN ?= 95
# File with one extended regular expression per line; keep it outside this repository.
LEAK_PATTERNS ?=

PYTEST := -m pytest -q -p no:cacheprovider
TOOLS := $(VENV)/.installed

export PYTHONDONTWRITEBYTECODE := 1

.DEFAULT_GOAL := help
.PHONY: help check test test-py38 lint coverage leak-check

help: ## List the targets
	@awk -F ':.*## ' '/^[a-z0-9-]+:.*## / { printf "%-12s %s\n", $$1, $$2 }' $(firstword $(MAKEFILE_LIST))

check: test test-py38 lint coverage leak-check ## Everything that must pass before a commit

test: $(TOOLS) ## Tests with the local Python
	$(VENV)/bin/python $(PYTEST)

test-py38: ## The same tests in python:3.8-slim (needs Docker)
	$(DOCKER) run --rm -e PYTHONDONTWRITEBYTECODE=1 -v "$(CURDIR)":/w:ro -w /w python:3.8-slim \
		sh -c "pip -q --disable-pip-version-check install --root-user-action=ignore pytest jinja2 pyyaml && python $(PYTEST)"

lint: $(TOOLS) ## Check Python with ruff and YAML with yamllint
	$(VENV)/bin/ruff check --no-cache .
	$(VENV)/bin/yamllint --strict .
	PYTHONPATH=tests $(VENV)/bin/python -c 'import render; print(render.pillar_example_text(), end="")' \
		| $(VENV)/bin/yamllint --strict -

coverage: $(TOOLS) ## Coverage of netbird/files/*.py, fails below COVERAGE_MIN percent
	@data=$$(mktemp -d); trap 'rm -rf "$$data"' EXIT; export COVERAGE_FILE="$$data/coverage"; \
	$(VENV)/bin/coverage run --branch --source=netbird/files $(PYTEST); \
	$(VENV)/bin/coverage report --show-missing --precision=1 --fail-under=$(COVERAGE_MIN)

# git grep: 0 is a match, 1 is no match, anything else is an error and must not pass.
leak-check: ## Search for the forbidden words of the file LEAK_PATTERNS
	@list="$(LEAK_PATTERNS)"; \
	if [ -z "$$list" ]; then echo "leak-check: set LEAK_PATTERNS to the file with the forbidden words" >&2; exit 1; fi; \
	if [ ! -f "$$list" ]; then echo "leak-check: no such file: $$list" >&2; exit 1; fi; \
	if [ ! -s "$$list" ]; then echo "leak-check: the file is empty: $$list" >&2; exit 1; fi; \
	if grep -qE '^[[:space:]]*$$' "$$list"; then echo "leak-check: empty line in $$list" >&2; exit 1; fi; \
	for where in --untracked --cached; do \
		code=0; git grep -nIE $$where -f "$$list" -- . || code=$$?; \
		case $$code in \
			0) echo "leak-check: forbidden words found ($$where)" >&2; exit 1 ;; \
			1) ;; \
			*) echo "leak-check: git grep failed" >&2; exit 1 ;; \
		esac; \
	done; \
	echo "leak-check: nothing found"

$(TOOLS): tests/requirements-dev.txt
	$(PYTHON) -m venv --clear "$(VENV)"
	$(VENV)/bin/pip -q --disable-pip-version-check install -r $<
	@touch $@
