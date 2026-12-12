.DEFAULT_GOAL := help

.PHONY: help up down k8s k8s-down aws onboard authentik helm-lint helm-template helm-install helm-uninstall strata strata-up strata-status strata-down

help:
	@printf 'Strata public bootstrap\n\n'
	@printf '  make strata      build the strata CLI (bin/strata)\n'
	@printf '  make strata-up   strata up (kind + ingress + chart)\n'
	@printf '  make strata-status / strata-down\n'
	@printf '  make up        local kind developer stack (legacy)\n'
	@printf '  make down      tear down the local kind stack\n'
	@printf '  make k8s       deploy to the current kubeconfig (build/push with flags)\n'
	@printf '  make k8s-down  remove Strata from the current cluster\n'
	@printf '  make aws       deploy the AWS CDK stack\n'
	@printf '  make onboard   onboard an application repo (REPO=../my-app)\n'
	@printf '  make authentik  re-apply the local Authentik SSO setup\n\n'
	@printf 'Portable Helm chart (recommended):\n'
	@printf '  make helm-lint     lint deploy/helm/strata\n'
	@printf '  make helm-template render the chart\n'
	@printf '  make helm-install  helm upgrade --install strata (ARGS="-f strata.yaml")\n'
	@printf '  make helm-uninstall\n'

up:
	./scripts/dev-kind-up.sh

down:
	./scripts/dev-kind-down.sh

k8s:
	./scripts/k8s-up.sh $(ARGS)

k8s-down:
	./scripts/k8s-down.sh $(ARGS)

aws:
	./scripts/aws-up.sh $(ARGS)

onboard:
	@test -n "$(REPO)" || (printf 'usage: make onboard REPO=../my-app [ARGS=...]\n' >&2; exit 2)
	./scripts/onboard-app.sh --repo "$(REPO)" $(ARGS)

authentik:
	./scripts/dev-kind-authentik.sh $(ARGS)

helm-lint:
	helm lint deploy/helm/strata

helm-template:
	helm template strata deploy/helm/strata -n strata $(ARGS)

helm-install:
	helm upgrade --install strata deploy/helm/strata -n strata --create-namespace $(ARGS)

helm-uninstall:
	helm uninstall strata -n strata

strata:
	go build -o bin/strata ./cmd/strata

strata-up: strata
	./bin/strata up $(ARGS)

strata-status: strata
	./bin/strata status $(ARGS)

strata-down: strata
	./bin/strata down $(ARGS)
