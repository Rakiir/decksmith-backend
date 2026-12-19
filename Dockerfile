### Build Stage###
FROM python:3.14-slim AS base
WORKDIR /app

# Install & Configure uv, compile python bytecode for faster startup
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Install dependencies first so docker can cache this layer
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project

# Install the python project itself
COPY src ./src
RUN chmod +x src/decksmith_backend/main.py
RUN uv sync --frozen --no-editable



### Runtime Stage ###
FROM base AS runtime
WORKDIR /app

# Fix CVEs in debian packages
RUN apt-get update && apt-get upgrade -y

# Copy the virtual environment created by uv in build stage
COPY --from=base /app/.venv /app/.venv

# Make the uv managed environment the default python environment
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Ensure appuser exists and owns the files
RUN useradd --create-home --shell /bin/bash appuser
RUN chown -R appuser:appuser /app
RUN chmod +774 /app

USER appuser

EXPOSE 8080
CMD ["decksmith-backend", "--env", "prod"]
