# Convenience only: GNU make is never a prerequisite. Every target is a documented command in README.md.
.PHONY: up down check migrate api

up:
	docker compose up -d --wait

down:
	docker compose down

check:
	scripts/check

migrate:
	cd src/backend && python -m alembic upgrade head

api:
	cd src/backend && python -m app.workers.api
