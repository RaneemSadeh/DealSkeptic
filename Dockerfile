FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" MODELS_DIR=/opt/models

# Packages first: they change less often than the code.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev
COPY data/companies.json ./data/companies.json
COPY data/facts ./data/facts
COPY evals ./evals
COPY examples ./examples

# Put the embedding models in the image, so a container starts without downloading.
RUN python -c "from dealskeptic.store import dense_model, sparse_model; dense_model(); sparse_model()"

RUN useradd --create-home app && mkdir -p runs && chown -R app data runs /opt/models
USER app

EXPOSE 8000 9000
CMD ["dealskeptic", "serve"]
