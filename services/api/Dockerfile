FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/bash n2b

COPY services/shared /tmp/shared
RUN pip install --no-cache-dir /tmp/shared

COPY services/api/pyproject.toml /app/pyproject.toml
COPY services/api/app /app/app
RUN pip install --no-cache-dir .

COPY fixtures /app/fixtures
RUN python /app/fixtures/generate_sample_files.py && chown -R n2b:n2b /app \
    && mkdir -p /data/desk && chown -R n2b:n2b /data

# Optional: measure coverage inside the running service (docker-compose.coverage.yml sets WITH_COVERAGE=1).
ARG WITH_COVERAGE=0
RUN if [ "$WITH_COVERAGE" = "1" ]; then \
      pip install --no-cache-dir "coverage>=7.6" && \
      SITE_DIR="$(python -c 'import site; print(site.getsitepackages()[0])')" && \
      echo "import coverage; coverage.process_startup()" \
        > "${SITE_DIR}/zz_coverage.pth" && \
      mkdir -p /cov && chmod 777 /cov; \
    fi

USER n2b
ENV PYTHONPATH=/app
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
