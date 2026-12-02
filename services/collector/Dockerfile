FROM python:3.11-slim

# Tolerate a flaky network (Docker Desktop DNS) while installing packages.
ENV PIP_DEFAULT_TIMEOUT=100 PIP_RETRIES=10

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/bash n2b

COPY services/shared /tmp/shared
RUN pip install --no-cache-dir /tmp/shared

COPY services/collector/pyproject.toml /app/pyproject.toml
COPY services/collector/n2b_collector /app/n2b_collector
RUN pip install --no-cache-dir . && chown -R n2b:n2b /app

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

CMD ["python", "-m", "n2b_collector.runner"]
