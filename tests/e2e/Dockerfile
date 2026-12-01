FROM mcr.microsoft.com/playwright:v1.50.0-noble

WORKDIR /e2e

RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-noto-core \
    fonts-thai-tlwg \
    python3 \
    python3-pip \
    && rm -rf /var/lib/apt/lists/* \
    && pip3 install --no-cache-dir --break-system-packages fpdf2 pillow

COPY fixtures /fixtures
RUN python3 /fixtures/generate_sample_files.py

COPY tests/e2e/package.json /e2e/package.json
RUN npm install

COPY tests/e2e/playwright.config.ts /e2e/playwright.config.ts
COPY tests/e2e/*.spec.ts /e2e/
RUN mkdir -p /e2e/screenshots && chown -R pwuser:pwuser /e2e /fixtures
USER pwuser

CMD ["npx", "playwright", "test"]
