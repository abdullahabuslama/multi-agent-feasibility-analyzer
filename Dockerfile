# One image with the API and the built dashboard, for Render (render.yaml)
# or any host that runs a container. See "Deploy" in README.md.

# --- 1. Build the React dashboard -------------------------------------------
FROM node:20-slim AS dashboard
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- 2. The Python app --------------------------------------------------------
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed \
    # Fewer glibc memory pools: Python with many threads (parallel agents)
    # otherwise holds much more memory than it uses. The free host has 512 MB.
    MALLOC_ARENA_MAX=2 \
    PORT=7860

# Run as a normal user, not root.
RUN useradd --create-home --uid 1000 user && mkdir /app && chown user:user /app
WORKDIR /app

# The dependencies from pyproject.toml, in their own layer, so a code change
# does not reinstall them. The code itself runs from /app, not site-packages.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt

COPY --chown=user:user . .
COPY --chown=user:user --from=dashboard /frontend/dist ./frontend/dist

USER user

# Build the knowledge base into the image. The embedding model and the
# Qdrant index are then ready at start, with no download and no ingest.
# The model download from Hugging Face sometimes fails on a busy build
# server, so try a few times before failing the build.
RUN for attempt in 1 2 3 4 5; do \
        python -m src.memory.ingest --rebuild && exit 0; \
        echo "Ingest failed (attempt $attempt), retrying in 20s"; sleep 20; \
    done; exit 1

EXPOSE 7860
# One worker only: runs are threads in this process, and local Qdrant and
# the SQLite run history are files that one process owns.
CMD ["sh", "-c", "uvicorn api.app:app --host 0.0.0.0 --port ${PORT}"]
