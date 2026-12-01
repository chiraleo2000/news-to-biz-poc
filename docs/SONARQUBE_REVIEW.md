# SonarQube Code & Security Audit Report (`news-to-biz-poc`)

## 1. Baseline Scan (Stage 1 Codebase — `services,console/src`)
- **Scanner**: SonarQube Community Build `26.11.0.134175` + `sonar-scanner-cli 8.5.0`
- **Total Open Issues**: `17` (`1` Blocker Vulnerability, `3` Minor Vulnerabilities, `8` Major Bugs, `5` Major Code Smells)
- **Security Hotspots**: `0`

| Severity | Type | Rule | Location | Message | Fix Applied |
|---|---|---|---|---|---|
| BLOCKER | VULNERABILITY | `secrets:S6698` | `services/shared/n2b_shared/config.py:8` | Hardcoded PostgreSQL password in `POSTGRES_URL` default | Removed hardcoded credentials from `config.py`; configured via `.env` & Compose env vars |
| MINOR | VULNERABILITY | `docker:S6471` | `services/api/Dockerfile:1` | Python image runs as `root` | Added dedicated non-root user `n2b` (`USER n2b`) |
| MINOR | VULNERABILITY | `docker:S6471` | `services/mcp/Dockerfile:1` | Python image runs as `root` | Added dedicated non-root user `n2b` (`USER n2b`) |
| MINOR | VULNERABILITY | `docker:S6471` | `services/worker/Dockerfile:1` | Python image runs as `root` | Added dedicated non-root user `n2b` (`USER n2b`) |
| MAJOR | BUG | `python:S7488` | `services/api/app/main.py:30` | `time.sleep()` inside `async` lifespan | Replaced with `await asyncio.sleep()` |
| MAJOR | BUG | `python:S7488` | `services/api/app/main.py:39` | `time.sleep()` inside `async` lifespan | Replaced with `await asyncio.sleep()` |
| MAJOR | BUG | `typescript:S9383` | `console/src/pages/DashboardPage.tsx:77` | Unhandled Promise in `useEffect` | Marked async calls with `void` / `async` handlers |
| MAJOR | BUG | `typescript:S9383` | `console/src/pages/JobsPage.tsx:75,173` | Unhandled Promise in `useEffect` / click | Marked async calls with `void` |
| MAJOR | BUG | `typescript:S9383` | `console/src/pages/RegistryPage.tsx:58` | Unhandled Promise in `useEffect` | Marked async calls with `void` |
| MAJOR | BUG | `typescript:S9383` | `console/src/pages/SourcesPage.tsx:84` | Unhandled Promise in `useEffect` | Marked async calls with `void` |
| MAJOR | BUG | `typescript:S9383` | `console/src/pages/UploadPage.tsx:218` | Unhandled Promise in `onChange` | Marked async calls with `void` |
| MAJOR | CODE_SMELL | `typescript:S6848` | `console/src/pages/JobsPage.tsx:215` | Non-native interactive `<div>` | Replaced with semantic `<button type="button">` |
| MAJOR | CODE_SMELL | `typescript:S6853` | `console/src/pages/UploadPage.tsx:151,165,179,188` | `<label>` not associated with control | Added `htmlFor` + matching `id` attributes |

---

## 2. Stage 2 Scan (`services,console/src`, 48 Indexed Files)
- **Total Open Issues**: **`0`** (`0` Bugs, `0` Vulnerabilities, `0` Code Smells)
- **Security Hotspots**: **`0`**
- **New Duplicated Lines Density**: `0.72%` (`OK`)

---

## 3. Full-Repository Audit (`sonar.sources=.`, All 81 Indexed Files Across 8 Languages)
Expanded `sonar-project.properties` to scan **every file** in `news-to-biz-poc/` (`docker-compose.yml`, all `Dockerfile`s, `fixtures/`, `scripts/`, `tests/`, `services/`, `console/src/`), plus strict **Python Ruff** and **TypeScript `tsc --noEmit`** checks.

### Additional Issues Found & Resolved (`11` SonarQube + `124` Ruff Lint/Security Issues)
| Severity / Tool | Rule | Location | Message | Fix Applied |
|---|---|---|---|---|
| BLOCKER (Sonar) | `secrets:S6698` | `docker-compose.yml:85,124,145,168,187,231` | Fallback password defaults in Compose `POSTGRES_URL` / secrets | Replaced all secret defaults with `${VAR:?set in .env}` required env refs |
| BLOCKER (Sonar) | `python:S930` | `fixtures/generate_sample_files.py:38` | Unexpected named argument `size` in `ImageFont.load_default(size=28)` | Added `_load_font(size=28)` with TrueType lookup and zero-arg `load_default()` fallback |
| MINOR (Sonar) | `docker:S6471` | `console/Dockerfile:8` | `nginx` image runs as `root` | Switched to `nginxinc/nginx-unprivileged:1.27-alpine` on port `8080` |
| MINOR (Sonar) | `docker:S6471` | `tests/backend/Dockerfile:1` | `python` image runs as `root` | Added `USER n2b` with ownership of `/tests` and `/fixtures` |
| MINOR (Sonar) | `docker:S6471` | `tests/e2e/Dockerfile:1` | Playwright image runs as `root` | Switched to `USER pwuser` with ownership of `/e2e` and `/fixtures` |
| MINOR (Sonar) | `typescript:S5332` | `tests/e2e/playwright.config.ts:9` | Hardcoded `http://console` protocol fallback | Switched to `process.env.BASE_URL` (injected via Compose) |
| Ruff (`124 → 0`) | `S608`, `S104`, `S310`, `S110`, `FAST002`, `B008`, `B905`, `SIM117`, `DTZ011`, `PIE810`, `I001` | Python across `services/`, `scripts/`, `fixtures/`, `tests/` | Dynamic SQL string in `_update_job`, `0.0.0.0` default host, `urlopen` scheme check, silent `except: pass`, un-annotated `Depends`, nested `with`, timezone-naive dates | Converted `_update_job` to static SQL (`COALESCE`), parameterized `MCP_HOST`, used `http.client` with scheme check in `sonar_scan.py`, added `logger.warning`, migrated to `Annotated[ActorContext, Depends(...)]` and combined `with` statements |

### Final Full-Repository Verification Snapshot
- **SonarQube (`sonar.sources=.`)**: `81` indexed files across `8` languages (`py`, `ts`, `js`, `css`, `web`, `docker`, `yaml`, `json`) → **`ISSUES_TOTAL: 0`**, **`HOTSPOTS_TOTAL: 0`**, **`new_violations: 0` (`OK`)**, **`new_duplicated_lines_density: 0.51%` (`OK`)**
  - *Quality Gate note*: Default "Sonar way" reports `ERROR` solely on `new_coverage` (`0.0% < 80%`) because live Docker E2E/integration tests run directly inside Compose containers rather than exporting a Cobertura XML report.
- **Python Ruff (`ruff check services scripts fixtures tests`)**: **`0` errors**
- **TypeScript (`tsc --noEmit` & Vite build)**: **`0` errors**
- **Docker Stack (`docker compose ps`)**: **`10/10` containers `Up (healthy)`**
- **Backend Integration Tests (`test-backend`)**: **`15 passed, 0 failed`**
- **Playwright E2E (`playwright-e2e` under non-root `pwuser`)**: **`2 passed, 0 failed`** (`0` console/page errors)

---

## 4. IDE Diagnostics & SonarLint / Pyrefly Remediation
Resolved the IDE diagnostics reported across Python (Pyrefly + SonarLint), React TypeScript, Dockerfile, and Playwright E2E specs:

| Tool / Rule | Target Files | Issue | Fix Applied |
|---|---|---|---|
| Pyrefly (`missing-import`) | `pyproject.toml` | Local workspace packages (`n2b_shared.*`) and container-only libs (`fpdf`, `magic`) unresolved on Windows host Python | Added `[tool.pyrefly]` with `search-path = ["services/shared", "services/api", "services/mcp", "services/worker"]` and `ignore-missing-imports = ["fpdf", "fpdf.*", "magic"]` |
| `python:S3776` (Cognitive Complexity) | `services/api/app/auth.py`, `services/worker/n2b_worker/ingest_worker.py`, `services/worker/n2b_worker/analyze_worker.py`, `scripts/sonar_scan.py` | Complex functions exceeded Cognitive Complexity threshold (15) | Extracted helper functions (`_verify_api_key`, `_wait_for_stores`, `_handle_processing_error`, `_handle_one_entry`, `_dispatch_step`, `_wait_for_ce_task`, `_run_scanner`, `_print_results`) |
| `python:S8415` (OpenAPI `responses`) | `services/api/app/routers/{admin,auth_router,ingest,internal_db,jobs,pipeline}.py` | FastAPI endpoints raising `HTTPException` lacked documented `responses` schemas | Added explicit `responses={...}` metadata on all `HTTPException`-raising endpoints and raised domain `LookupError`/`ValueError` from helpers |
| `python:S1192` | `services/api/app/routers/ingest.py` | Duplicated SQL literal `"SELECT * FROM source_configs WHERE source_id = %s"` | Extracted `_SQL_GET_SOURCE` constant |
| `python:S7503` | `services/mcp/n2b_mcp/ingest.py` | `async def health_endpoint` without `await` | Converted to synchronous `def health_endpoint` |
| `python:S8572` | `services/worker/n2b_worker/{ingest_worker,tag_worker,analyze_worker}.py` | Logging exception in `except` with `logger.error(..., exc)` | Switched to `logger.exception(...)` |
| `typescript:S9382` | `console/src/pages/UploadPage.tsx` | `await` inside loops in polling and multi-file upload | Replaced with `Promise.all(...)` (`uploadSingleFile`) |
| `docker:S7031` | `tests/e2e/Dockerfile` | Consecutive `RUN` instructions (`apt-get` and `pip3`) | Merged into a single `RUN` layer while preserving `USER pwuser` |
| `typescript:S2925` & `S5332` | `tests/e2e/stage1.spec.ts`, `tests/e2e/stage2_workflow.spec.ts` | `page.waitForTimeout(...)` calls and `"http://api:8000"` protocol fallback | Replaced sleeps with observable assertions (`expect(...).toBeVisible` / `expect.poll`) and removed insecure URL fallback |

### Final Post-Remediation Verification
- **SonarQube (`sonar.sources=.`)**: `82` indexed files across `8` languages → **`CE_STATUS: SUCCESS`**, **`ISSUES_TOTAL: 0`**, **`HOTSPOTS_TOTAL: 0`**
- **Python Ruff (`python -m ruff check services scripts fixtures tests`)**: **`0` errors** (`All checks passed!`)
- **TypeScript (`tsc --noEmit` on `console` & `tests/e2e`)**: **`0` errors**
- **Docker Stack (`docker compose ps`)**: **`10/10` containers `running (healthy)`** (`sonarqube` stopped cleanly after scan)
- **Backend Integration Tests (`test-backend`)**: **`15 passed, 1 warning in 4.38s`**
- **Playwright E2E (`playwright-e2e` under `pwuser`)**: **`2 passed (10.1s)`** (`stage1.spec.ts`, `stage2_workflow.spec.ts`)
