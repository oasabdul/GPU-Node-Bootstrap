SHELL := /bin/sh
UV ?= uv
PYTEST_MARKERS ?= not integration and not gpu

.PHONY: help install lock lint format typecheck test test-all integration gpu demo build check clean coverage config-validate

help:
	@printf '%s\n' \
		'gpu-node-bootstrap development targets:' \
		'  make install          Create .venv and install editable dev dependencies' \
		'  make lint             ruff check .' \
		'  make format           ruff format . (then check)' \
		'  make typecheck        mypy src' \
		'  make test             pytest without integration/gpu markers' \
		'  make test-all         pytest including all markers' \
		'  make integration      pytest -m integration (disposable host only)' \
		'  make gpu              pytest -m gpu (NVIDIA hardware only)' \
		'  make demo             Run the hardware-free deterministic demo' \
		'  make build            Build sdist and wheel with uv' \
		'  make check            lint + typecheck + test + build' \
		'  make config-validate  Validate the example configuration' \
		'  make clean            Remove build/test caches and dist'

install:
	$(UV) venv
	$(UV) pip install -e '.[dev]'

lock:
	$(UV) lock

lint:
	$(UV) run ruff check .

format:
	$(UV) run ruff format .
	$(UV) run ruff check .

typecheck:
	$(UV) run mypy src

test:
	$(UV) run pytest -m "$(PYTEST_MARKERS)" -q

test-all:
	$(UV) run pytest -q

integration:
	$(UV) run pytest -m integration -q

gpu:
	$(UV) run pytest -m gpu -q

demo:
	./examples/demo.sh

build:
	$(UV) build

check: lint typecheck test build

coverage:
	$(UV) run pytest -m "$(PYTEST_MARKERS)" --cov=gpu_node_bootstrap --cov-report=term-missing

config-validate:
	$(UV) run gpu-bootstrap --config examples/config/gpu-bootstrap.yaml config validate

clean:
	rm -rf build dist .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage .coverage.*
	find src tests examples -type d -name __pycache__ -prune -exec rm -rf {} +