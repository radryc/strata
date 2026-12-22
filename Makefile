.DEFAULT_GOAL := help

CLUSTER ?= kind
DEPS_ARGS ?=

.PHONY: help deps deps-check go-check strata strata-up strata-status strata-down demo helm-lint helm-template helm-install helm-uninstall e2e-ui e2e-ui-install e2e-ui-full e2e-api-smoke e2e-api e2e-otel e2e-coverage e2e-cleanup e2e-schemas load-smoke load-baseline load-knee load-stress load-spike load-soak load-regression load-composite load-correlate

help:
	@printf 'Strata — Helm + Guardian install path\n\n'
	@printf '  make deps           check host tools (go, docker, kubectl, helm, kind/k3d);\n'
	@printf '                      offer to download and install missing ones\n'
	@printf '  make deps-check     report missing host tools and exit non-zero\n'
	@printf '  make deps DEPS_ARGS="-y"  install missing tools without prompting\n'
	@printf '  make deps CLUSTER=k3d (or existing) checks the matching toolset\n\n'
	@printf '  make strata         build the strata CLI (bin/strata)\n'
	@printf '  make strata-up      check/install deps, then strata up (kind + ingress + chart)\n'
	@printf '  make strata-status  strata status\n'
	@printf '  make strata-down    strata down\n'
	@printf '  make demo           interactive feature tour\n'
	@printf '  make demo ARGS="--all --yes"\n\n'
	@printf 'Portable Helm chart:\n'
	@printf '  make helm-lint      lint deploy/helm/strata\n'
	@printf '  make helm-template  render the chart\n'
	@printf '  make helm-install   helm upgrade --install strata (ARGS="-f strata.yaml")\n'
	@printf '  make helm-uninstall\n'
	@printf '\nFunctional E2E tests:\n'
	@printf '  make e2e-ui-install  npm install Playwright harness + e2e tooling\n'
	@printf '  make e2e-ui          read-only UI smoke against the local cluster\n'
	@printf '  make e2e-ui-full     full UI + journeys (mutation enabled)\n'
	@printf '  make e2e-api-smoke   fast read-only API contract smoke\n'
	@printf '  make e2e-api         full API contract/negative/mutating matrix\n'
	@printf '  make e2e-otel        OTel trace-propagation canary\n'
	@printf '  make e2e-coverage    catalog -> tests/waivers coverage report\n'
	@printf '  make e2e-cleanup     sweep e2e-* fixture residue\n'
	@printf '  make e2e-schemas     regenerate/verify OpenAPI manifests from API catalog\n'
	@printf '\nLoad tests (k6):\n'
	@printf '  make load-smoke      cross-service k6 smoke\n'
	@printf '  make load-baseline SCENARIO=doctor-query\n'
	@printf '  make load-knee SCENARIO=doctor-query\n'
	@printf '  make load-stress SCENARIO=doctor-query\n'
	@printf '  make load-spike SCENARIO=guardian\n'
	@printf '  make load-soak SCENARIO=composite\n'
	@printf '  make load-regression SCENARIO=doctor-query\n'
	@printf '  make load-composite\n'
	@printf '  make load-correlate RUN=e2e/load/results/<run>\n'

deps:
	./scripts/ensure-deps.sh --cluster $(CLUSTER) $(DEPS_ARGS)

deps-check:
	./scripts/ensure-deps.sh --check --cluster $(CLUSTER) $(DEPS_ARGS)

go-check:
	@./scripts/ensure-deps.sh --check --need go $(DEPS_ARGS)

strata: go-check
	go build -o bin/strata ./cmd/strata

strata-up: deps
	@$(MAKE) --no-print-directory strata
	./bin/strata up $(ARGS)

strata-status: strata
	./bin/strata status $(ARGS)

strata-down: strata
	./bin/strata down $(ARGS)

demo:
	./scripts/strata-demo.py $(ARGS)

e2e-ui-install:
	cd e2e && npm install
	cd e2e/ui && npm install

e2e-ui:
	cd e2e/ui && node run.mjs $(ARGS)

e2e-ui-full:
	cd e2e/ui && node run.mjs --mode full $(ARGS)

e2e-api-smoke:
	node e2e/api/run.mjs --profile smoke --mode readonly $(ARGS)

e2e-api:
	node e2e/api/run.mjs --profile full --mode full $(ARGS)

e2e-otel:
	node e2e/observability/verify-otel.mjs $(ARGS)

e2e-coverage:
	node e2e/coverage/report.mjs $(ARGS)

e2e-cleanup:
	node e2e/cleanup.mjs $(ARGS)

e2e-schemas:
	node e2e/schemas/scripts/generate-from-catalog.mjs
	node e2e/schemas/scripts/verify-routes.mjs

load-smoke:
	SCENARIO=smoke PROFILE=smoke ./e2e/load/scripts/run-load.sh $(ARGS)

load-baseline:
	SCENARIO="$(or $(SCENARIO),doctor-query)" PROFILE=baseline ./e2e/load/scripts/run-load.sh $(if $(RATE),rate=$(RATE),) $(if $(DURATION_SECONDS),duration_seconds=$(DURATION_SECONDS),)

load-knee:
	SCENARIO="$(or $(SCENARIO),doctor-query)" PROFILE=knee ./e2e/load/scripts/run-load.sh $(if $(BASE_RATE),rate=$(BASE_RATE),) $(if $(PEAK_RATE),peak_rate=$(PEAK_RATE),) $(if $(STAGE_SECONDS),stage_seconds=$(STAGE_SECONDS),) $(if $(DURATION_SECONDS),duration_seconds=$(DURATION_SECONDS),)

load-stress:
	SCENARIO="$(or $(SCENARIO),doctor-query)" PROFILE=stress ./e2e/load/scripts/run-load.sh $(if $(BASE_RATE),rate=$(BASE_RATE),) $(if $(PEAK_RATE),peak_rate=$(PEAK_RATE),) $(if $(STAGE_SECONDS),stage_seconds=$(STAGE_SECONDS),) $(if $(DURATION_SECONDS),duration_seconds=$(DURATION_SECONDS),)

load-spike:
	SCENARIO="$(or $(SCENARIO),guardian)" PROFILE=spike ./e2e/load/scripts/run-load.sh $(if $(BASE_RATE),rate=$(BASE_RATE),) $(if $(BURST_RATE),burst_rate=$(BURST_RATE),) $(if $(DURATION_SECONDS),duration_seconds=$(DURATION_SECONDS),)

load-soak:
	SCENARIO="$(or $(SCENARIO),composite)" PROFILE=soak ./e2e/load/scripts/run-load.sh $(if $(RATE),rate=$(RATE),) $(if $(DURATION_SECONDS),duration_seconds=$(DURATION_SECONDS),)

load-regression:
	SCENARIO="$(or $(SCENARIO),doctor-query)" PROFILE=regression ./e2e/load/scripts/run-load.sh $(if $(RATE),rate=$(RATE),) $(if $(DURATION_SECONDS),duration_seconds=$(DURATION_SECONDS),)

load-composite:
	SCENARIO=composite PROFILE="$(or $(PROFILE),baseline)" ./e2e/load/scripts/run-load.sh $(if $(RATE),rate=$(RATE),) $(if $(DURATION_SECONDS),duration_seconds=$(DURATION_SECONDS),)

load-correlate:
	@test -n "$(RUN)" || (echo "usage: make load-correlate RUN=e2e/load/results/<run>" >&2; exit 2)
	node e2e/load/scripts/correlate.mjs --run "$(RUN)" $(ARGS)

helm-lint:
	helm lint deploy/helm/strata

helm-template:
	helm template strata deploy/helm/strata -n strata $(ARGS)

helm-install:
	helm upgrade --install strata deploy/helm/strata -n strata --create-namespace $(ARGS)

helm-uninstall:
	helm uninstall strata -n strata
