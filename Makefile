PYTHON ?= .venv/bin/python
QDRANT_URL ?= http://127.0.0.1:6335

.PHONY: venv up down test bench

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
