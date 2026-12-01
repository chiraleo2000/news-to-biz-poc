FROM python:3.11-slim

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

USER n2b
ENV PYTHONPATH=/app

CMD ["python", "-m", "n2b_collector.runner"]
