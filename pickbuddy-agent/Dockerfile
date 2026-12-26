FROM python:3.12-slim
WORKDIR /app/pickbuddy-agent
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-dev --no-install-project
ENV PATH="/app/pickbuddy-agent/.venv/bin:$PATH"
COPY buddy buddy
COPY market market
COPY data data
CMD ["python","-m","uvicorn","market.api:app","--host","0.0.0.0","--port","8041","--no-access-log"]
