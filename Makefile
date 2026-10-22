PYTHON ?= .venv/bin/python
QDRANT_URL ?= http://127.0.0.1:6335

.PHONY: venv up down test bench fiqa fiqa-smoke scaling tenants verify

venv:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt

up:
	docker compose up -d

down:
	docker compose down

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

verify:
	PYTHONPATH=src $(PYTHON) scripts/verify_results.py
