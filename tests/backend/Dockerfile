FROM python:3.11-slim

WORKDIR /tests

COPY services/shared /tmp/shared
RUN pip install --no-cache-dir /tmp/shared && \
    pip install --no-cache-dir "pytest>=8.2.0" "httpx>=0.27.0" "mcp>=1.6.0,<2.0.0" "fpdf2>=2.7.9" "pillow>=10.3.0"

COPY fixtures /fixtures
RUN python /fixtures/generate_sample_files.py

COPY tests/backend /tests/backend
RUN useradd --create-home --shell /bin/sh n2b && chown -R n2b:n2b /tests /fixtures
USER n2b

CMD ["pytest", "-v", "/tests/backend"]
