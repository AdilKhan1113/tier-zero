# `app` is one image for the web application and the worker. Docker Compose uses it.
# `online` adds Postgres, for a demo on the internet. It comes last, so hosts that just build this file get it.

FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM python:3.12-slim-trixie AS app
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
ENV UV_LINK_MODE=copy UV_NO_CACHE=1 UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1 TIERZERO_ROOT=/app TIERZERO_CACHE_DIR=/app/.cache
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY tierzero ./tierzero
RUN uv sync --locked --no-dev && python -m compileall -q tierzero
COPY tierzero.toml ./
# The embedding model becomes part of the image, so starting the demo needs no download.
RUN .venv/bin/python -c "from tierzero.config import get_settings as s; from tierzero.retrieval.embeddings import get_embedder; get_embedder(s().retrieval.embedding_model, s().cache_dir)"
COPY data ./data
COPY docs/results ./docs/results
COPY docker/one-container.sh ./
COPY --from=web /web/dist ./web/dist
RUN useradd --system --no-create-home tierzero
USER tierzero
ENTRYPOINT ["/app/.venv/bin/tierzero"]

# The same Debian release as above, so Python can simply be copied.
FROM pgvector/pgvector:pg17-trixie AS online
COPY --from=app /usr/local /usr/local
COPY --from=app /app /app
COPY docker/online.sh /app/
ENV PYTHONUNBUFFERED=1 TIERZERO_ROOT=/app TIERZERO_CACHE_DIR=/app/.cache
WORKDIR /app
RUN install -d -o postgres -g postgres /app/pgdata && ldconfig
USER postgres
# The search index is built here, because it would take minutes on a tenth of a processor.
RUN /app/online.sh --prepare
EXPOSE 8000
STOPSIGNAL SIGTERM
ENTRYPOINT ["/app/online.sh"]
CMD []
