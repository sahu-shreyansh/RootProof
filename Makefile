.PHONY: setup up down wipe test lint format smoke secrets

setup: ## Install Python dependencies and the git hooks
	uv sync --all-packages
	uv run pre-commit install

up: ## Build and start everything
	docker compose up -d --build --wait

down: ## Stop everything, keep the data
	docker compose down

wipe: ## Stop everything and delete the local data
	docker compose down --volumes

test: ## Unit and API tests (starts PostgreSQL and Redis if needed)
	docker compose up -d --wait postgres redis
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .

smoke: ## Check the running stack end to end
	uv run python scripts/smoke.py

secrets: ## Scan the whole git history for secrets
	docker run --rm -v "$(CURDIR):/repo" zricethezav/gitleaks:v8.30.1 git /repo --redact --verbose
