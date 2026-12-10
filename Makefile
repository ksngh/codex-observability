SHELL := /bin/bash
OBS_PYTHON ?= python3.12

.PHONY: setup doctor dev test build verify-trace

setup:
	uv venv --allow-existing --python "$(OBS_PYTHON)" --cache-dir .local/uv-cache
	uv pip install --python .venv/bin/python --cache-dir .local/uv-cache -r backend/requirements.txt
	npm --prefix frontend ci

doctor:
	OBS_PYTHON="$(OBS_PYTHON)" ./scripts/doctor.sh

dev:
	./scripts/dev.sh

test:
	.venv/bin/python -m pytest -q

build:
	npm --prefix frontend run build

verify-trace:
	@test -n "$(BUNDLE)" || (echo 'Specify BUNDLE=/absolute/path/to/trace-bundle'; exit 2)
	PYTHONPATH=backend .venv/bin/python scripts/verify_trace.py "$(BUNDLE)"
