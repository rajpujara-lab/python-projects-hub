.DEFAULT_GOAL := help
.PHONY: help venv install data run run-date full-refresh schedule dashboard test lint format \
        check docker-build docker-up docker-down clean

VENV   ?= .venv
PYTHON ?= $(VENV)/bin/python
DATE   ?=

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

venv: ## Create the virtual environment
	python3 -m venv $(VENV)

install: venv ## Install dependencies into the virtual environment
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt

data: ## Generate sample raw data (dirty + clean)
	$(PYTHON) -m src.generate_sample_data

run: ## Run the ETL pipeline (incremental upsert)
	$(PYTHON) -m src.pipeline --generate-sample-data

run-date: ## Run a single day partition: make run-date DATE=2025-01-31
	@test -n "$(DATE)" || (echo "Usage: make run-date DATE=YYYY-MM-DD" && exit 1)
	$(PYTHON) -m src.pipeline --date $(DATE)

full-refresh: ## Rebuild the warehouse from scratch
	$(PYTHON) -m src.pipeline --full-refresh

schedule: ## Run now, then on the configured cron schedule
	$(PYTHON) -m src.pipeline --schedule

dashboard: ## Launch the Streamlit dashboard on http://localhost:8501
	$(PYTHON) -m streamlit run src/dashboard.py

test: ## Run the test suite
	$(PYTHON) -m pytest -q

lint: ## Lint and check formatting with ruff
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

format: ## Auto-fix lint issues and format code
	$(PYTHON) -m ruff check . --fix
	$(PYTHON) -m ruff format .

check: lint test ## Lint + test

docker-build: ## Build the Docker image
	docker compose build

docker-up: ## Run ETL once, then start the dashboard
	docker compose up --build

docker-down: ## Stop containers
	docker compose --profile scheduler down

clean: ## Remove caches and generated data
	rm -rf .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -f data/raw/* data/rejected/* data/warehouse/*
