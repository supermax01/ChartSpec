.PHONY: bootstrap up down logs seed profile export-preview verify-gold apply-ontology export-ontology eval-smoke eval drift mcp ui-dev ui-build test lint check-compose

bootstrap:
	./scripts/bootstrap_upstream.sh

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

seed:
	uv run python scripts/seed_clinical_db.py --drop

profile:
	uv run python scripts/profile_demo_cohort.py

export-preview:
	uv run python scripts/export_ontology_artifacts.py --offline-preview

verify-gold:
	uv run python -m chartspec.eval.verify_gold_sql

apply-ontology:
	uv run python scripts/apply_clinical_ontology.py --run-probes

export-ontology:
	uv run python scripts/export_ontology_artifacts.py

eval-smoke:
	./scripts/run_three_arm_eval.sh --smoke

eval:
	./scripts/run_three_arm_eval.sh

drift:
	uv run python scripts/check_ontology_drift.py --check-live-db

mcp:
	./scripts/run_mcp.sh

ui-dev:
	cd web && npm run dev

ui-build:
	cd web && npm run build

test:
	uv run pytest -v

lint:
	uv run ruff check services/ tests/ chartspec/ scripts/

check-compose:
	docker compose --env-file .env.example config --quiet
