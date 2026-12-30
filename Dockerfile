FROM ghcr.io/astral-sh/uv:0.12-python3.13-trixie-slim
WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app app
COPY data data
RUN useradd --no-create-home web
USER web
EXPOSE 8000
# One process only: cases live in memory.
CMD [".venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
