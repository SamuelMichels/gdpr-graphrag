.PHONY: help install fetch data load test lint neo4j-up neo4j-down neo4j-logs clean

help:
	@echo "install     install dependencies (editable, with dev extras)"
	@echo "fetch       download the GDPR source HTML from EUR-Lex"
	@echo "data        parse the source into data/out/gdpr.json"
	@echo "load        load data/out/gdpr.json into Neo4j (needs neo4j-up)"
	@echo "test        run the test suite"
	@echo "lint        run ruff"
	@echo "neo4j-up    start local Neo4j (http://localhost:7474)"
	@echo "neo4j-down  stop local Neo4j"

install:
	python -m pip install -e ".[dev]"

fetch:
	python scripts/fetch_source.py

data:
	python -m gdpr_graphrag.parse_gdpr

load:
	python -m gdpr_graphrag.load_neo4j

test:
	pytest -q

lint:
	ruff check .

neo4j-up:
	docker compose up -d
	@echo "Neo4j Browser: http://localhost:7474"

neo4j-down:
	docker compose down

neo4j-logs:
	docker compose logs -f neo4j

clean:
	rm -rf data/out/* .pytest_cache .ruff_cache
