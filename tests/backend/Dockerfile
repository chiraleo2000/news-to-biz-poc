FROM python:3.11-slim

# Tolerate a flaky network (Docker Desktop DNS) while installing packages.
ENV PIP_DEFAULT_TIMEOUT=100 PIP_RETRIES=10

WORKDIR /tests

# Tolerate a slow / flaky package index when the image is (re)built on a laptop network.
ENV PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=10

RUN apt-get update && apt-get install -y --no-install-recommends libmagic1 \
    && rm -rf /var/lib/apt/lists/*

COPY services/shared /tmp/shared
COPY services/worker /tmp/worker
RUN pip install --no-cache-dir /tmp/shared /tmp/worker && \
    pip install --no-cache-dir \
        "pytest>=8.2.0" \
        "pytest-cov>=5.0.0" \
        "httpx>=0.27.0" \
        "mcp>=1.6.0,<2.0.0" \
        "fpdf2>=2.7.9" \
        "pillow>=10.3.0" \
        "fastapi>=0.115.0"

# The API package is imported directly (not installed) so its app/data/*.json seed tables are available.
COPY services/api/app /tests/api/app
ENV PYTHONPATH=/tests/api

COPY fixtures /fixtures
RUN python /fixtures/generate_sample_files.py

COPY tests/backend /tests/backend
RUN useradd --create-home --shell /bin/sh n2b && chown -R n2b:n2b /tests /fixtures
USER n2b

CMD ["pytest", "-v", "/tests/backend", "--cov=n2b_shared", "--cov=n2b_worker", "--cov=app.seed", "--cov-report=term-missing:skip-covered"]
