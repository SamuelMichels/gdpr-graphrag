.PHONY: help install fetch data load index serve eval up test lint neo4j-up neo4j-down neo4j-logs clean

help:
	@echo "install     install dependencies (editable, with dev extras)"
	@echo "fetch       download the GDPR source HTML from EUR-Lex"
	@echo "data        parse the source into data/out/gdpr.json"
	@echo "load        load data/out/gdpr.json into Neo4j (needs neo4j-up)"
	@echo "index       embed chunks and recitals into Neo4j (needs GOOGLE_API_KEY)"
	@echo "serve       run the API at http://localhost:8000/docs"
	@echo "eval        compare vector-only and hybrid retrieval on the question set"
	@echo "up          run everything in containers: database, indexing, API"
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

index:
	python -m gdpr_graphrag.embed

serve:
	uvicorn gdpr_graphrag.api:app --reload

eval:
	python -m gdpr_graphrag.evaluate

up:
	docker compose up --build

test:
	pytest -q

lint:
	ruff check .

neo4j-up:
	docker compose up -d neo4j
	@echo "Neo4j Browser: http://localhost:7474"

neo4j-down:
	docker compose down

neo4j-logs:
	docker compose logs -f neo4j

clean:
	rm -rf data/out/* .pytest_cache .ruff_cache
