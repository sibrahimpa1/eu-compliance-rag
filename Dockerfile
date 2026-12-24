FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FASTEMBED_CACHE_PATH=/models

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# bake the embedding model into the image so start-up needs no download
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"

COPY lexrag ./lexrag
COPY data/corpus.json data/replay.json ./data/
COPY data/raw ./data/raw
COPY data/workspace ./data/workspace
COPY data/samples ./data/samples
COPY evals ./evals

# the service writes only to /app/var; everything else in the image is read-only for it
RUN useradd --system --uid 10001 clause && mkdir -p /app/var && chown clause /app/var && chmod -R a+rX /models
USER clause

EXPOSE 8000
CMD ["uvicorn", "lexrag.api:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "20"]
