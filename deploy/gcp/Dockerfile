# The API service and the worker job share this image; the job overrides the command.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable --extra hosted
RUN useradd --create-home --uid 10001 app && mkdir -p /tmp/co-scientist && chown app /tmp/co-scientist
USER app
ENTRYPOINT ["co-scientist"]
CMD ["hosted", "serve", "--host", "0.0.0.0"]
