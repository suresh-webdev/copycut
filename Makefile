SHELL := /bin/bash
PY ?= python3.12
VENV := .venv
BIN := $(VENV)/bin
RENDERER := services/renderer
FIXTURE ?= himachal
FRAME ?= 300
BUILD := build

PY_SRC := packages/schema/python/src packages/media/src services/api/src services/analyzer/src \
          services/footage/src services/exporter/src services/assistant/src eval/aurashot_eval

.PHONY: help setup schema test test-py test-ts lint fmt typecheck check guardrails hooks eval render still recreate export api clean

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-10s %s\n", $$1, $$2}'

setup: ## Create .venv, install Python packages (editable) and renderer deps
	test -d $(VENV) || $(PY) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r requirements-dev.txt
	cd $(RENDERER) && npm ci

schema: ## Regenerate Pydantic + TypeScript bindings from the JSON Schema
	PYTHON_BIN=$(CURDIR)/$(BIN) packages/schema/scripts/generate.sh

test: test-py test-ts ## Run all tests

test-py:
	$(BIN)/pytest

test-ts:
	cd $(RENDERER) && npm test --silent

lint: ## ruff lint + format check
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

fmt: ## Auto-format Python
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

typecheck: ## mypy --strict + tsc
	$(BIN)/mypy $(PY_SRC)
	cd $(RENDERER) && npm run --silent typecheck

check: lint typecheck test ## Everything CI runs

guardrails: ## Lean/security/privacy rules from guardrails.toml (+ the checker's own tests)
	$(BIN)/python scripts/check_guardrails.py
	$(BIN)/pytest -q scripts/tests

hooks: ## Install git hooks: commit message rules, guardrails + ruff
	git config core.hooksPath .githooks

eval: ## Run eval benchmarks (none wired yet — metrics live in eval/aurashot_eval)
	@echo "No benchmarks wired yet. See eval/README.md and eval/THRESHOLDS.md."; exit 1

$(BUILD)/props-$(FIXTURE).json: templates/$(FIXTURE)_v1.json
	@mkdir -p $(BUILD)
	$(BIN)/python -c "import json,sys; json.dump({'project': json.load(open('$<'))}, open('$@','w'))"

render: $(BUILD)/props-$(FIXTURE).json ## Render a fixture to build/<fixture>.mp4
	cd $(RENDERER) && npx remotion render src/index.ts Project $(CURDIR)/$(BUILD)/$(FIXTURE).mp4 \
		--props=$(CURDIR)/$(BUILD)/props-$(FIXTURE).json

still: $(BUILD)/props-$(FIXTURE).json ## Render one frame (FRAME=n) to build/<fixture>-<n>.png
	cd $(RENDERER) && npx remotion still src/index.ts Project $(CURDIR)/$(BUILD)/$(FIXTURE)-$(FRAME).png \
		--props=$(CURDIR)/$(BUILD)/props-$(FIXTURE).json --frame=$(FRAME)

recreate: ## Rebuild the reference Reel from its template JSON and score it (build/recreate/)
	$(BIN)/python -m aurashot_eval.reconstruction \
		--template templates/$(FIXTURE)_v1.json --reference templates/videos/template.mp4

export: ## Build the editor export package (Phase 2 — not implemented)
	@echo "Exporter not implemented yet (Phase 2). See services/exporter."; exit 1

api: ## Run the API locally with dev auth (Bearer dev:<user_id>)
	AURASHOT_API_ENV=dev AURASHOT_API_DEV_AUTH=true $(BIN)/uvicorn aurashot_api.main:app --reload --port 8000

clean:
	rm -rf $(BUILD) .pytest_cache .mypy_cache .ruff_cache
