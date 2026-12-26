SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := test
.PHONY: version setup test verify check test-native test-go test-web test-browser test-prototype test-schedule test-installed-guard

# Linux development only. These targets never install a service or contact registered devices.
setup:
	rustup toolchain install $$(awk -F'"' '/^channel = / {print $$2}' rust-toolchain.toml) --profile minimal --component rustfmt,clippy
	cargo fetch --locked
	cd bridge && go mod download
	cd bridge/web && pnpm install --frozen-lockfile
	cd web/prototype && pnpm install --frozen-lockfile

test: check test-native test-schedule

verify: test test-go test-web

version:
	python3 -B ops/version.py show

check:
	python3 -B ops/version.py check
	git diff --check
	git diff --cached --check
	python3 -B ops/ci/check_public.py
	python3 -B -m unittest discover -s tests/operations
	python3 -B ops/ci/plan.py
	@while IFS= read -r -d '' path; do node --check "$$path"; done < <(git ls-files -z -- '*.js' '*.cjs')
	@while IFS= read -r -d '' path; do bash -n "$$path"; done < <(git ls-files -z -- '*.sh')

test-native:
	cargo fmt --all --check
	cargo test --workspace --locked
	cargo clippy --workspace --all-targets --locked -- -D warnings

test-go:
	cd bridge && go mod verify && go mod tidy -diff && go test ./... && go vet ./...
	@tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	  bash deploy/wayland-portal/build.sh bridge "$$tmp/server" "$$tmp/direct" "$$tmp/probes"

test-web: test-prototype test-browser

test-prototype:
	cd web/prototype && pnpm typecheck && pnpm build

test-browser:
	@tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	  bash deploy/build-next.sh "$$tmp/next" --web-only; \
	  export NODE_PATH="$$PWD/bridge/web/node_modules"; \
	  for test in tests/*.cjs; do node "$$test" "$$tmp/next/fleet"; done

test-schedule:
	python3 -B tests/isolated_schedule.py

# Requires the matching system-owned guard. This target is never substituted by the fixture.
test-installed-guard:
	python3 -B -m unittest discover -s tests -p 'test_network_schedule.py'
	python3 -B -m unittest discover -s tests -p 'test_windows_recovery.py'
