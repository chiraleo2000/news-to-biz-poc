# News-to-Biz PoC (ส่วนที่ 1: นำเข้าและจัดระเบียบข้อมูล)

ระบบนี้ทำตามแผน `diagrams/News-to-Biz แผนพัฒนา PoC บน Docker.md` และแผนผัง `diagrams/news-to-biz-Dataflow-architecture_v16-polish-preview.png`

```
ช่องทางนำเข้า                      Gateway            Step 1-7                                     ปลายทาง 4 ฐาน
A อัปโหลดไฟล์            ┐                                                                         ┌ MinIO (raw / parsed / structured / internal)
B Collector (RSS/เว็บ)    ├─→ collected_payload ─→ 1 รับเข้า → 2 อ่านต้นฉบับ → 3 กำกับคำ → 4 กราฟ ─┼ PostgreSQL + pgvector (record / chunk / เวกเตอร์ / evidence)
C AI agent (REST / MCP)   │   + provenance          → 5 เทียบกฎหมาย → 6 สัญญาณ → 7 Ontology      ├ Neo4j (โหนด / เส้น)
D TinyFish / โอเพนซอร์ส   ┘   + กันซ้ำด้วย hash                                                      └ Obsidian vault (ไฟล์ .md)
```

> ส่วนที่ 3 (การค้นพบโอกาส, `data-api` / `mcp-data`) อยู่นอกเกณฑ์ตรวจรับของ PoC นี้ ดูสถานะจริงที่ [`docs/PLAN_COVERAGE.md`](docs/PLAN_COVERAGE.md)

## 1. ติดตั้ง

ต้องมี Docker Desktop (Compose v2) เท่านั้น

```powershell
copy .env.example .env      # แก้รหัสผ่านใน .env ก่อนใช้งานจริง
docker compose up -d --build
docker compose ps           # ทุกบริการต้องเป็น (healthy)
```

| บริการ | URL (เครื่องตัวเอง) |
| --- | --- |
| หน้าเว็บ Console | http://127.0.0.1:13000 |
| API (Swagger) | http://127.0.0.1:18010/docs |
| MCP นำเข้าข้อมูล | http://127.0.0.1:8101/mcp |
| MinIO Console | http://127.0.0.1:19001 |
| Neo4j Browser | http://127.0.0.1:17474 |

พอร์ตแก้ได้ใน `.env` (`N2B_*_PORT`) ค่าเริ่มต้นเลี่ยงพอร์ตของโปรเจกต์อื่นบนเครื่อง

## 2. เข้าใช้งาน

เปิด Console แล้วล็อกอินด้วยบัญชีทดลอง (อีเมลตามด้านล่าง รหัสผ่านคือค่า `DEMO_*_PASSWORD` ใน `.env`) หรือกดสลับบทบาทที่มุมขวาบน

| บทบาท | อีเมล | ทำอะไรได้ |
| --- | --- | --- |
| admin | admin@betimes.local | ทุกอย่าง รวมถึงจัดการคีย์ อนุมัติแหล่ง สั่งตัวดึง |
| user | user@betimes.local | ส่งข้อมูล ตั้งคำสำคัญ |
| viewer | viewer@betimes.local | ดูอย่างเดียว ส่งข้อมูลไม่ได้ |

**เริ่มจากเมนู "เริ่มต้นเชื่อมข้อมูล"** หน้านี้มีคำสั่งคัดลอกได้ (bash หรือ PowerShell) ปุ่มลองส่งข้อมูลของแต่ละช่องทาง ตัวติดตามงานสด และแผงตรวจว่าข้อมูลถึงทั้ง 4 ฐานหรือยัง

## 3. เชื่อมข้อมูลแต่ละช่องทาง

คีย์ด้านล่างเป็นคีย์ทดลองที่ seed ให้ (**เปลี่ยนก่อนใช้จริง**: Console → การเชื่อมต่อ → หมุนคีย์ คีย์ใหม่แสดงครั้งเดียว)

| การเชื่อมต่อ | คีย์ทดลอง | ใช้กับ |
| --- | --- | --- |
| `CONN-AGENT-01` | `n2b_dev_agent_key_001` | ช่องทาง C (REST) และ `/v1/tools/*` |
| `CONN-MCP-01` | `n2b_dev_mcp_key_001` | ช่องทาง C (MCP) |
| `CONN-WEBHOOK-01` | `n2b_dev_webhook_key_001` | ช่องทาง D (webhook) |

ทุกคำสั่งใช้ `Authorization: Bearer <คีย์>` ผลตอบกลับมี `job_id` ให้ติดตามที่หน้า "สถานะงาน" หรือ `GET /v1/jobs/{job_id}`

### A อัปโหลดไฟล์ (PDF / Word / ข้อความ / ZIP)
- ในเว็บ: การเชื่อมต่อ → แท็บ "ส่งเอกสาร"
- ผ่าน API 3 ขั้น: `POST /v1/uploads` (ได้ `payload_id` กับ `proxy_upload_path`) → `PUT` ไฟล์ → `POST /v1/uploads/{payload_id}/commit`
- ส่งไฟล์เดิมซ้ำ = `duplicate`

### B ตัวดึงอัตโนมัติ (collector)
- แหล่งที่เปิดใช้อยู่ดึงตามเวลา (cron) เอง
- เพิ่มแหล่ง: แท็บ "ขอเพิ่มแหล่ง" แล้วให้ admin อนุมัติ (draft → tested → approved → active)
- สั่งดึงทันที (admin): ปุ่ม "รันตัวดึง RSS ตอนนี้" หรือ `POST /v1/collector/run {"source_id":"SRC-RSS-01"}`
- ผลรอบล่าสุดอยู่ใน Redis hash `n2b:collect:last` (in / dedup / out / fail)
- จำนวนรายการต่อรอบของ RSS ตั้งด้วย `COLLECTOR_RSS_LIMIT` (ค่าเริ่มต้น 20)

### C AI agent
REST:
```bash
curl -X POST http://127.0.0.1:13000/api/v1/ingest/documents \
  -H "Authorization: Bearer n2b_dev_agent_key_001" -H "Content-Type: application/json" \
  -d '{"source_id":"SRC-NEWS-03","type":"news","title":"หัวข้อ","url":"https://example.com/1","text":"เนื้อหา"}'
```
MCP (Cursor / Claude): ใส่ใน `mcp.json`
```json
{ "mcpServers": { "news-to-biz": { "url": "http://127.0.0.1:8101/mcp", "headers": { "Authorization": "Bearer n2b_dev_mcp_key_001" } } } }
```
เครื่องมือ: `submit_document`, `submit_urls`, `request_upload` / `commit_upload`, `propose_keywords`, `get_job_status`, `search_web`, `fetch_url`, `search_evidence` รายละเอียดใน [`docs/MCP_CONNECTOR.md`](docs/MCP_CONNECTOR.md)

### D TinyFish และเครื่องมือโอเพนซอร์ส
- **Webhook** (provider ส่งผลมาให้): `POST /v1/webhooks/{provider}` โดย provider = `tinyfish` | `crawl4ai` | `searxng` | `generic` รับ `text`, `markdown`, `content` หรือ `result` (JSON) และใช้ `run_id` เป็นตัวกันซ้ำ
- **ให้ระบบค้น/ดึงเอง**: `docker compose --profile crawl up -d` แล้วตั้ง `FETCH_PROVIDER=crawl4ai` / `SEARCH_PROVIDER=searxng` ใน `.env` ทดลองด้วย `POST /v1/tools/search`
- ทุก payload บันทึก `provenance.provider` สลับ provider ได้โดยไม่แก้ pipeline
- การเชื่อม TinyFish จริง (ต้องมีบัญชีและคีย์ของ TinyFish) ยังไม่ได้ทดสอบกับบริการจริง ตอนนี้ทดสอบด้วย webhook จำลอง

## 4. ตรวจว่าข้อมูลถึงปลายทางครบ

- หน้าหลัก และ "เริ่มต้นเชื่อมข้อมูล" มีแผง "ปลายทาง 4 ฐาน" แสดงผล reconcile
- API: `GET /v1/pipeline/reconcile?settle_seconds=20` (ต้องล็อกอิน) เทียบ MinIO ↔ PostgreSQL ↔ Neo4j ↔ vault และบอกตัวอย่าง ID ที่ขาด ผลที่ถูกต้องคือ `mismatches = 0`

## 5. รันเทสต์

```powershell
# Backend: unit + contract + integration + acceptance ตามแผน (ต้องขึ้น stack ก่อน) พร้อม mock RSS สำหรับช่องทาง B
docker compose -f docker-compose.yml -f docker-compose.e2e.yml --profile test run --rm --build test-backend

# เฉพาะชุดตรวจรับตามเกณฑ์ 7 ข้อของแผน
docker compose -f docker-compose.yml -f docker-compose.e2e.yml --profile test run --rm test-backend pytest -v /tests/backend/test_plan_acceptance.py

# UI end-to-end (Playwright) ภาพหน้าจอไปอยู่ใน tests/e2e/screenshots
docker compose --profile test run --rm --build playwright-e2e

# SonarQube
docker compose --profile sonar up -d sonarqube      # http://127.0.0.1:9000 (admin/admin ครั้งแรก)
docker compose --profile sonar run --rm sonar-scanner -Dsonar.token=<token>
```

`docker-compose.e2e.yml` เพิ่มเว็บ RSS จำลองและอนุญาตให้ collector เข้าถึงที่อยู่ภายใน (ปกติระบบกัน SSRF ไม่ให้ดึงที่อยู่ภายใน)

## 6. แก้ปัญหาที่พบบ่อย

| อาการ | สาเหตุ / วิธีแก้ |
| --- | --- |
| งานเป็น `duplicate` | เคยส่งเนื้อหาเดียวกันแล้ว ตั้งใจให้ไม่สร้างซ้ำ เปลี่ยนเนื้อหาแล้วลองใหม่ |
| งานค้างที่ `tagged` ไม่เข้ากราฟ | Step 3 กรองออกเพราะไม่ตรงคำสำคัญ (ต้นฉบับยังอยู่ใน raw) ดูหน้า "คำสำคัญ" |
| งานเป็น `fail` | ดูข้อความผิดพลาดที่หน้า "สถานะงาน" และ stream `n2b:dlq` |
| 401 / 403 / 429 | คีย์ผิดหรือถูกหมุนแล้ว / บทบาท viewer / เกินโควตารายวันของการเชื่อมต่อ |
| ช่องทาง D ไม่ตอบ | ยังไม่ได้เปิด `--profile crawl` หรือยังไม่ได้ตั้งค่า provider |
| `docker compose build` โหลดแพ็กเกจไม่ได้ (DNS timeout) | เครือข่ายของ Docker Desktop สะดุด ลอง build ซ้ำ หรือรีสตาร์ท Docker Desktop |
| แผง 4 ฐานเป็นสีแดง | รอประมาณ 20 วินาทีให้ worker ทำเสร็จแล้วกด "ตรวจอีกครั้ง" ถ้ายังแดงดูตัวอย่าง ID ที่ขาดในรายละเอียด |
