# Must match @playwright/test in shoplab/frontend/package.json.
PLAYWRIGHT_VERSION = 1.66.1
PLAYWRIGHT_IMAGE = mcr.microsoft.com/playwright:v$(PLAYWRIGHT_VERSION)-noble
BROWSER = rootproof-browser

.PHONY: setup up down wipe test lint lint-web format smoke e2e reset-check journeys secrets

setup: ## Install Python and frontend dependencies, and the git hooks
	uv sync --all-packages
	cd shoplab/frontend && npm ci
	uv run pre-commit install

up: ## Build and start everything, and migrate Rootproof's database
	docker compose up -d --build --wait
	docker compose run --rm -T --build rootproof-migrate </dev/null

down: ## Stop everything, keep the data
	docker compose down

wipe: ## Stop everything and delete the local data
	docker compose down --volumes

test: ## Unit and API tests (starts PostgreSQL and Redis if needed)
	docker compose up -d --wait postgres rootproof-postgres redis
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

lint-web: ## Lint, type check and unit test the frontend
	cd shoplab/frontend && npm run lint && npm run typecheck && npm test

format:
	uv run ruff check --fix .
	uv run ruff format .

smoke: ## Check the running stack end to end
	uv run python scripts/smoke.py

e2e: ## Browser tests against the running stack
	docker run --rm --init --ipc=host --network host --user "$$(id -u):$$(id -g)" -e HOME=/tmp -e CI \
		-v "$(CURDIR)/shoplab/frontend:/work" -w /work $(PLAYWRIGHT_IMAGE) npm run e2e

reset-check: ## Check on the running stack that two resets give identical data (erases it)
	uv run python scripts/reset_check.py

journeys: ## Run the journeys on the running stack (erases the shop's data)
	@docker rm -f $(BROWSER) >/dev/null 2>&1 || true
	@trap 'docker rm -f $(BROWSER) >/dev/null 2>&1' EXIT; trap 'exit 130' INT TERM HUP; \
	docker run -d --rm --init --ipc=host -p 127.0.0.1:3005:3005 --name $(BROWSER) $(PLAYWRIGHT_IMAGE) \
		npx -y playwright@$(PLAYWRIGHT_VERSION) run-server --host 0.0.0.0 --port 3005 >/dev/null || exit 1; \
	for i in $$(seq 90); do docker logs $(BROWSER) 2>&1 | grep -q Listening && break; sleep 1; done; \
	docker logs $(BROWSER) 2>&1 | grep -q Listening || { echo "the browser server did not start"; exit 1; }; \
	uv run pytest -q tests/journeys && uv run rootproof journey all --device both

secrets: ## Scan the whole git history for secrets
	docker run --rm -v "$(CURDIR):/repo" zricethezav/gitleaks:v8.30.1 git /repo --redact --verbose
