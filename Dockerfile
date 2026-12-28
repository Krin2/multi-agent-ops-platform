FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencias primero: la capa se reutiliza mientras no cambie pyproject.toml.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .

COPY data ./data

# Sin privilegios de root; el índice local se escribe en /app/data/index.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data/index \
    && chown -R app:app /app/data
USER app

EXPOSE 8000
CMD ["python", "-m", "ops_platform.api"]