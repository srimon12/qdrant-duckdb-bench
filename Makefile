PYTHON ?= .venv/bin/python
QDRANT_URL ?= http://127.0.0.1:6335
QDRANT_COMPARE_URL ?= http://127.0.0.1:6336

.PHONY: venv up down compare-up compare-down test bench fiqa fiqa-smoke scaling tenants qdrant-probes verify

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

scaling: data/fiqa/docs.jsonl
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.scaling --qdrant $(QDRANT_URL)

tenants: data/fiqa/docs.jsonl
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.tenants --qdrant $(QDRANT_URL)

qdrant-probes:
	PYTHONPATH=src $(PYTHON) -m hybrid_lake.qdrant_bench --qdrant $(QDRANT_URL) --qdrant-1200 $(QDRANT_COMPARE_URL) --qdrant-nopipnn http://127.0.0.1:6337

verify:
	PYTHONPATH=src $(PYTHON) scripts/verify_results.py
