# One image for every ShopLab Python service. Compose picks the command.
# Build context: the repository root.
FROM python:3.12-slim
RUN pip install --no-cache-dir uv==0.11.32
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1 PATH=/app/.venv/bin:$PATH
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY shoplab/backend/pyproject.toml shoplab/backend/
RUN uv sync --frozen --no-dev --package shoplab --no-install-workspace
COPY shoplab/backend/shoplab shoplab/backend/shoplab
RUN uv sync --frozen --no-dev --package shoplab --no-editable
RUN useradd --system app
USER app
