ifeq ($(OS),Windows_NT)
PYTHON ?= .venv/Scripts/python.exe
else
PYTHON ?= .venv/bin/python
endif
QDRANT_URL ?= http://127.0.0.1:6335
QDRANT_COMPARE_URL ?= http://127.0.0.1:6336
QDRANT_PIPNN_URL ?= http://127.0.0.1:6339
# Optional extension-arm inputs only. The standalone benchmark targets never use them.
QDRANT_GRPC_URL ?= http://127.0.0.1:6338
QDRANT_EXTENSION ?=
QDRANT_EXTENSION_REPO ?=

.PHONY: venv up down compare-up compare-down test bench fiqa fiqa-smoke fiqa-ext ext-smoke extras-ext scaling tenants qdrant-probes verify

venv:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt

up:
	docker compose up -d

down:
	docker compose down

compare-up:
	docker compose --profile compare up -d

compare-down:
	docker compose --profile compare down

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

bench:
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.bench --qdrant $(QDRANT_URL) --corpus fixture

data/fiqa/docs.jsonl:
	PYTHONPATH=src $(PYTHON) data/download.py fiqa

fiqa: data/fiqa/docs.jsonl
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.fiqa --qdrant $(QDRANT_URL)

fiqa-smoke: data/fiqa/docs.jsonl
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.fiqa --qdrant $(QDRANT_URL) --max-docs 1000 --max-queries 50

fiqa-ext: data/fiqa/docs.jsonl
	@test -n "$(QDRANT_EXTENSION)" || { echo "Set QDRANT_EXTENSION to a built DuckDB 2.0.1 .duckdb_extension for the optional extension arm." >&2; exit 2; }
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.fiqa --qdrant $(QDRANT_URL) \
		--extension "$(QDRANT_EXTENSION)" --ext-grpc-url "$(QDRANT_GRPC_URL)" \
		$(if $(strip $(QDRANT_EXTENSION_REPO)),--extension-repo "$(QDRANT_EXTENSION_REPO)")

ext-smoke: data/fiqa/docs.jsonl
	@test -n "$(QDRANT_EXTENSION)" || { echo "Set QDRANT_EXTENSION to a built DuckDB 2.0.1 .duckdb_extension for the optional extension arm." >&2; exit 2; }
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.fiqa --qdrant $(QDRANT_URL) \
		--max-docs 1000 --max-queries 50 \
		--extension "$(QDRANT_EXTENSION)" --ext-grpc-url "$(QDRANT_GRPC_URL)" \
		$(if $(strip $(QDRANT_EXTENSION_REPO)),--extension-repo "$(QDRANT_EXTENSION_REPO)")

extras-ext:
	@test -n "$(QDRANT_EXTENSION)" || { echo "Set QDRANT_EXTENSION to a built DuckDB 2.0.1 .duckdb_extension for the optional extension arm." >&2; exit 2; }
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.extras --qdrant $(QDRANT_URL) \
		--extension "$(QDRANT_EXTENSION)" --ext-grpc-url "$(QDRANT_GRPC_URL)" \
		$(if $(strip $(QDRANT_EXTENSION_REPO)),--extension-repo "$(QDRANT_EXTENSION_REPO)")

scaling: data/fiqa/docs.jsonl
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.scaling --qdrant $(QDRANT_URL)

tenants: data/fiqa/docs.jsonl
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.tenants --qdrant $(QDRANT_URL)

qdrant-probes:
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.qdrant_bench --qdrant $(QDRANT_URL) --qdrant-1200 $(QDRANT_COMPARE_URL) --qdrant-pipnn $(QDRANT_PIPNN_URL) --qdrant-nopipnn http://127.0.0.1:6337 --only pipnn
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.qdrant_bench --qdrant $(QDRANT_URL) --qdrant-1200 $(QDRANT_COMPARE_URL) --qdrant-pipnn $(QDRANT_PIPNN_URL) --qdrant-nopipnn http://127.0.0.1:6337 --only turbo

verify:
	PYTHONPATH=src $(PYTHON) scripts/verify_results.py
