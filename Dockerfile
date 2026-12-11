FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
COPY data/out ./data/out
# Editable on purpose: settings.py resolves data/ relative to the source tree.
RUN pip install --no-cache-dir -e .
RUN useradd --no-create-home app
USER app
EXPOSE 8000
CMD ["sh", "-c", "uvicorn gdpr_graphrag.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
