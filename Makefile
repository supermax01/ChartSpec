.PHONY: bootstrap up down logs doctor seed profile export-preview verify-gold apply-ontology apply-sepsis3 governance export-ontology compile-fhir contracts drift verify-receipt eval-smoke eval ui-fixtures mcp ui-dev ui-build ui-docker test lint check-compose

bootstrap:
	./scripts/bootstrap_upstream.sh

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

doctor:
	uv run chartspec doctor

seed:
	uv run chartspec seed --drop

profile:
	uv run python scripts/profile_demo_cohort.py

export-preview:
	uv run chartspec export --offline-preview

verify-gold:
	uv run python -m chartspec.eval.verify_gold_sql --no-write

apply-ontology:
	uv run chartspec apply --run-probes

apply-sepsis3:
	uv run chartspec apply --pack sepsis3_sofa --run-probes

governance:
	uv run chartspec governance --ensure-readonly-role

export-ontology:
	uv run chartspec export

compile-fhir:
	uv run chartspec compile-fhir

contracts:
	uv run chartspec drift --check-contracts

drift:
	uv run chartspec drift --check-live-db --check-contracts

verify-receipt:
	@test -n "$(RECEIPT)" || (echo "Usage: make verify-receipt RECEIPT=path/to/chartspec-attestation.json" && exit 1)
	uv run chartspec verify-receipt "$(RECEIPT)" --reexecute

ui-fixtures:
	uv run python scripts/generate_ui_demo_fixtures.py

eval-smoke:
	./scripts/run_three_arm_eval.sh --smoke

eval:
	./scripts/run_three_arm_eval.sh

mcp:
	./scripts/run_mcp.sh

ui-dev:
	set -a; [ -f .env ] && . ./.env; set +a; cd web && npm install && npm run dev -- -p 3010

ui-build:
	cd web && npm run build

ui-docker:
	docker compose --profile ui up -d --build chartspec-ui

test:
	uv run pytest -v

lint:
	uv run ruff check services/ tests/ chartspec/ scripts/

check-compose:
	docker compose --env-file .env.example config --quiet
