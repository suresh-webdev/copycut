SHELL := /bin/bash
PY ?= python3.12
VENV := .venv
BIN := $(VENV)/bin
RENDERER := engine/renderer
FIXTURE ?= himachal
FRAME ?= 300
BUILD := build

PY_SRC := packages/schema/python/src packages/media/src server/api/src studio/analyzer/src \
          engine/footage/src engine/exporter/src engine/assistant/src studio/eval/copycut_eval

.PHONY: help setup schema test test-py test-ts lint fmt typecheck check guardrails hooks analyze eval render render-project still recreate match export api editor models template-audio clean

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-10s %s\n", $$1, $$2}'

setup: ## Create .venv, install Python packages (editable) and renderer deps
	test -d $(VENV) || $(PY) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r requirements-dev.txt
	cd $(RENDERER) && npm ci
	@cd $(RENDERER) && npx remotion browser ensure >/dev/null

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

analyze: ## Turn a Reel into a template automatically: make analyze REEL=file → build/analyze/template.json
	@test -n "$(REEL)" || (echo "usage: make analyze REEL=<video file>"; exit 1)
	$(BIN)/python -m copycut_analyzer.run --reel "$(REEL)"

eval: ## Analyzer benchmark: analyse the Himachal reference and score it against the hand-made key
	$(BIN)/python -m copycut_analyzer.run --reel templates/videos/template.mp4 --id himachal_auto
	$(BIN)/python -m copycut_eval.template_compare --key templates/himachal_v1.json \
		--auto $(BUILD)/analyze/template.json

$(BUILD)/props-$(FIXTURE).json: templates/$(FIXTURE)_v1.json
	@mkdir -p $(BUILD)
	$(BIN)/python -c "import json,sys; json.dump({'project': json.load(open('$<'))}, open('$@','w'))"

render: $(BUILD)/props-$(FIXTURE).json ## Render a fixture to build/<fixture>.mp4
	cd $(RENDERER) && npx remotion render src/index.ts Project $(CURDIR)/$(BUILD)/$(FIXTURE).mp4 \
		--props=$(CURDIR)/$(BUILD)/props-$(FIXTURE).json

render-project: ## Final MP4: make render-project PROJECT=<json> MEDIA=<dir> [OUT=<mp4>]
	@test -n "$(PROJECT)" || (echo "usage: make render-project PROJECT=<json> MEDIA=<dir> [OUT=<mp4>]"; exit 1)
	@test -n "$(MEDIA)" || (echo "usage: make render-project PROJECT=<json> MEDIA=<dir> [OUT=<mp4>]"; exit 1)
	@$(BIN)/python -m copycut_media.final_render --project "$(PROJECT)" --media "$(MEDIA)" \
		--out "$(if $(OUT),$(OUT),$(BUILD)/export.mp4)" --renderer "$(RENDERER)"

still: $(BUILD)/props-$(FIXTURE).json ## Render one frame (FRAME=n) to build/<fixture>-<n>.png
	cd $(RENDERER) && npx remotion still src/index.ts Project $(CURDIR)/$(BUILD)/$(FIXTURE)-$(FRAME).png \
		--props=$(CURDIR)/$(BUILD)/props-$(FIXTURE).json --frame=$(FRAME)

recreate: ## Rebuild the reference Reel from its template JSON and score it (build/recreate/)
	$(BIN)/python -m copycut_eval.reconstruction \
		--template templates/$(FIXTURE)_v1.json --reference templates/videos/template.mp4

export: ## Editor package (Resolve/Premiere): make export PROJECT=<json> MEDIA=<dir> [OUT=<zip>]
	@test -n "$(PROJECT)" || (echo "usage: make export PROJECT=<json> MEDIA=<dir> [OUT=<zip>]"; exit 1)
	@test -n "$(MEDIA)" || (echo "usage: make export PROJECT=<json> MEDIA=<dir> [OUT=<zip>]"; exit 1)
	@$(BIN)/python -m copycut_exporter.package --project "$(PROJECT)" --media "$(MEDIA)" \
		--out "$(if $(OUT),$(OUT),$(BUILD)/export-package.zip)" --renderer "$(RENDERER)"

api: ## Run the API locally with dev auth (Bearer dev:<user_id>)
	COPYCUT_API_ENV=dev COPYCUT_API_DEV_AUTH=true $(BIN)/uvicorn copycut_api.main:app --reload --port 8000

template-audio: ## Each template's own sound, from its reference video → build/template-audio/<id>.m4a (bundled into the app; never committed)
	@mkdir -p $(BUILD)/template-audio
	@for t in templates/*.json; do id=$$(basename $$t .json); \
		v=templates/videos/$$(echo $$id | sed 's/^travel_//').mp4; [ $$id = himachal_v1 ] && v=templates/videos/template.mp4; \
		[ -f $$v ] && ffmpeg -v error -y -i $$v -vn -c:a copy -movflags +faststart $(BUILD)/template-audio/$$id.m4a || echo "no sound for $$id"; \
	done; ls $(BUILD)/template-audio | wc -l

embeddings: ## Reference-frame embeddings of a template for content matching → build/embeddings/<fixture>_v1.npz
	$(BIN)/python -m copycut_analyzer.embed_template --template templates/$(FIXTURE)_v1.json \
		--reel templates/videos/template.mp4 --out $(BUILD)/embeddings/$(FIXTURE)_v1.npz

match: ## Fill the template from your own videos: make match FOOTAGE=dir [MUSIC=file] → build/match/ (default music: the reference Reel's audio)
	@test -n "$(FOOTAGE)" || (echo "usage: make match FOOTAGE=<folder of videos> [MUSIC=<audio file>]"; exit 1)
	$(BIN)/python -m copycut_footage.match --template templates/$(FIXTURE)_v1.json \
		--footage "$(FOOTAGE)" --music "$(if $(MUSIC),$(MUSIC),templates/videos/template.mp4)" --render

grade: ## Per-clip colour correction of a filled project: make grade [PROJECT=build/match/project.json MEDIA=build/match/public] → build/grade/
	$(BIN)/python -m copycut_footage.grade --project "$(if $(PROJECT),$(PROJECT),$(BUILD)/match/project.json)" \
		--media "$(if $(MEDIA),$(MEDIA),$(BUILD)/match/public)" --out $(BUILD)/grade

editor: ## Local guided editor with live preview at http://127.0.0.1:8000/dev/editor (run `make recreate` first)
	COPYCUT_API_ENV=dev COPYCUT_API_DEV_AUTH=true COPYCUT_API_DEV_MEDIA_DIR=$(BUILD)/recreate/public \
		$(BIN)/uvicorn copycut_api.main:app --port 8000

models: ## Download the analyzer's open models once (pinned revision + sha256) → ~/.cache/copycut/models
	$(BIN)/python scripts/fetch_models.py

clean:
	rm -rf $(BUILD) .pytest_cache .mypy_cache .ruff_cache
