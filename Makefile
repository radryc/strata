.DEFAULT_GOAL := help

.PHONY: help strata strata-up strata-status strata-down demo helm-lint helm-template helm-install helm-uninstall e2e-ui e2e-ui-install

help:
	@printf 'Strata — Helm + Guardian install path\n\n'
	@printf '  make strata         build the strata CLI (bin/strata)\n'
	@printf '  make strata-up      strata up (kind + ingress + chart)\n'
	@printf '  make strata-status  strata status\n'
	@printf '  make strata-down    strata down\n'
	@printf '  make demo           interactive feature tour\n'
	@printf '  make demo ARGS="--all --yes"\n\n'
	@printf 'Portable Helm chart:\n'
	@printf '  make helm-lint      lint deploy/helm/strata\n'
	@printf '  make helm-template  render the chart\n'
	@printf '  make helm-install   helm upgrade --install strata (ARGS="-f strata.yaml")\n'
	@printf '  make helm-uninstall\n'
	@printf '\nUI E2E tests:\n'
	@printf '  make e2e-ui-install  npm install Playwright harness\n'
	@printf '  make e2e-ui          run UI E2E against the local cluster\n'

strata:
	go build -o bin/strata ./cmd/strata

strata-up: strata
	./bin/strata up $(ARGS)

strata-status: strata
	./bin/strata status $(ARGS)

strata-down: strata
	./bin/strata down $(ARGS)

demo:
	./scripts/strata-demo.py $(ARGS)

e2e-ui-install:
	cd e2e/ui && npm install

e2e-ui:
	cd e2e/ui && node run.mjs $(ARGS)

helm-lint:
	helm lint deploy/helm/strata

helm-template:
	helm template strata deploy/helm/strata -n strata $(ARGS)

helm-install:
	helm upgrade --install strata deploy/helm/strata -n strata --create-namespace $(ARGS)

helm-uninstall:
	helm uninstall strata -n strata
