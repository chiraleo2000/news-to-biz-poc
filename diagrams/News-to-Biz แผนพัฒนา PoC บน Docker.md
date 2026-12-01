# News-to-Biz: แผนพัฒนา PoC บน Docker (กระบวนการตามแผนผัง + MCP นำเข้าข้อมูล)

Dec 1, 2026 · @Someone

แอปนี้แบ่งเป็นสามส่วน และ PoC นี้ทำ **ส่วนที่ 1**: ระบบนำเข้าและประมวลผลข้อมูลจากหลายช่องทาง (อัปโหลด, โค้ดที่รันอัตโนมัติ, agent, TinyFish และเครื่องมือโอเพนซอร์ส) แล้วส่งทั้งข้อมูลดิบและผลวิเคราะห์ลงฐานข้อมูล (ส่วนที่ 2) ตามภาพสถาปัตยกรรม ทั้งหมดรันด้วย `docker compose` ส่วนที่ 3 (เช่น Claude Cowork) จะต่อทีหลังผ่าน API / MCP ที่เปิดจากฐานข้อมูล

## 1. ขอบเขต: ส่วนที่ 1 ของแอป

PoC สร้างส่วนที่ 1 ให้ครบวงจร คือรับข้อมูลได้ทุกช่องทาง ประมวลผล แล้วเขียนลงฐานข้อมูลของส่วนที่ 2 ได้ถูกต้องและตรวจย้อนกลับได้ ส่วนที่ 3 ที่เป็นผู้ใช้ข้อมูลจะต่อทีหลังผ่าน API / MCP

&#91;embedded content: แอป 3 ส่วน · PoC ทำส่วนที่ 1 และ 2\]

กรอบน้ำเงินคือสิ่งที่ PoC นี้สร้าง เส้นประคือช่องทางที่วางสัญญาไว้และทำในภายหลัง

| ส่วน | ใน PoC | รายละเอียด |
| --- | --- | --- |
| ส่วนที่ 1: นำเข้าและประมวลผล | ทำทั้งหมด | 4 ช่องทางนำเข้า, Ingestion Gateway, Step 1–7, Console เรียบง่ายสำหรับเชื่อมต่อแหล่งและดูสถานะ |
| ส่วนที่ 2: ฐานข้อมูล | ทำทั้งหมด | MinIO (raw, parsed, structured), PostgreSQL + pgvector, Neo4j, Obsidian vault |
| ช่องทางต่อส่วนที่ 3 | วางสัญญาไว้ก่อน | API / MCP ฝั่งอ่านทำหลังส่วนที่ 1 ผ่านเกณฑ์ (หัวข้อ 9) |
| ส่วนที่ 3: ผู้ใช้ข้อมูล เช่น Claude Cowork | ยังไม่ทำ | Discovery, Futures Wheel, Opportunity Recognition |

ที่ยังไม่ทำในส่วนที่ 1: LINE webhook, ตัวเชื่อม SharePoint / OneDrive จริง (PoC ใช้โฟลเดอร์ใน MinIO แทน), Vault (ใช้ Docker secrets) และ SSO

### ผ่านเกณฑ์ "ใช้งานได้" เมื่อ

1. `docker compose up` ครั้งเดียว ทุกบริการผ่าน healthcheck
2. เข้าได้ครบสี่ช่องทาง คืออัปโหลด, collector ที่รันตามรอบ, agent ผ่าน REST หรือ MCP, และ TinyFish / เครื่องมือโอเพนซอร์ส โดยแต่ละช่องมีตัวอย่างข้อมูลที่เข้าจนจบ
3. ทุกรายการจบที่สถานะ stored, duplicate หรือ fail พร้อมเหตุผล ไม่มีงานค้างไร้สถานะ
4. ข้อมูลดิบและผลวิเคราะห์ไปถึงฐานครบ: ไฟล์ใน MinIO, record / chunk / เวกเตอร์ใน PostgreSQL, โหนดและเส้นใน Neo4j, ไฟล์ `.md` ใน Obsidian vault
5. ทุก record ย้อนไปถึงไฟล์ต้นฉบับและข้อความที่อ้าง (`evidence_span`) ได้
6. ส่งซ้ำหรือรันงานซ้ำแล้วไม่เกิดข้อมูลซ้ำ
7. ช่องทางหนึ่งล้ม ช่องทางอื่นยังเข้าต่อได้ และเห็นสาเหตุใน `job_status`

หมายเหตุ: ชื่อเครื่องมือ โมเดล และเวอร์ชันเป็นข้อเสนอ ควรตรวจสิทธิ์ใช้งานและเวอร์ชันล่าสุดก่อนล็อกลงสเปก

## 2. ช่องทางนำเข้า 4 ช่องทาง

ทุกช่องทางผลิตข้อมูลชนิดเดียวกัน คือ `collected_payload` เข้า Gateway เดียว ต่างกันที่ว่าใครเป็นผู้เริ่มและข้อมูลมาจากไหน จึงเพิ่มช่องทางใหม่ได้โดยไม่แตะขั้นประมวลผล

| ช่องทาง | ใครเริ่ม | เข้า Gateway ทาง | เหมาะกับ |
| --- | --- | --- | --- |
| A อัปโหลด | คน (USER) | Console หรือ `POST /v1/uploads` (presigned URL) | รายงาน PDF ผลสำรวจ เอกสารภายใน ไฟล์จำนวนมาก (ZIP) |
| B โค้ดที่รันอัตโนมัติ | ตัวตั้งเวลา (`collector-runner`) | เรียก Gateway ภายใน | RSS, Sitemap, API, ตัวดึงเฉพาะหน่วยงานหรือราชกิจจาฯ |
| C Agent | Claude / Gemini agent | `POST /v1/ingest/*` หรือ Ingest MCP | agent ที่อ่านเว็บหรือเอกสารแล้วส่งสิ่งที่พบเข้ามา |
| D TinyFish และโอเพนซอร์ส | ตัวตั้งเวลา, agent หรือ webhook | adapter ฝั่งเซิร์ฟเวอร์ → Gateway | ค้นเว็บ ดึงหน้าเว็บ ติดตามการเปลี่ยนแปลง |

### 2.1 A: อัปโหลด

1. USER ลากไฟล์หรือ ZIP ใน Console หรือเรียก API ระบบออก presigned URL ของ MinIO ให้อัปโหลดตรง (ไฟล์ไม่ผ่าน API) แล้วเรียก commit
2. ต้องระบุ `type` (`report`, `law`, `agency`, `news`) และ `source_id` ที่ Admin เปิดไว้ ส่วน `title` และ `published_at` ใส่หรือไม่ก็ได้
3. รับ PDF, DOCX, HTML, TXT, MD, CSV และภาพสแกน (ผ่าน OCR) ZIP แตกเป็นรายการ ไฟล์หนึ่งไฟล์คือหนึ่ง payload
4. ตรวจ SHA-256 ตอนอัปโหลด ซ้ำ = `duplicate`, ตรวจ MIME จริง และจำกัดขนาด
5. USER เห็นแถวสถานะต่อไฟล์: queued → parsing → tagged → graph → stored หรือ fail

### 2.2 B: โค้ดที่รันอัตโนมัติ (collector)

Collector คือโมดูล Python เล็ก ๆ ที่ลงทะเบียนด้วย decorator กำหนดเวลา และคืนรายการข้อมูล คอนเทนเนอร์ `collector-runner` รันตามเวลาแล้วส่งเข้า Gateway ตัวอย่างอินเทอร์เฟซที่ต้องสร้าง:

```python
from n2b.collect import collector, Item

@collector(source_id="SRC-RSS-OECD", cron="0 */6 * * *", type="news")
def oecd_ai_feed(ctx):
    for e in ctx.rss("https://oecd.ai/en/feed"):
        yield Item(url=e.link, title=e.title, published_at=e.published,
                   text=ctx.fetch_text(e.link))
```

- **การรัน** APScheduler ในคอนเทนเนอร์เดียว รันเฉพาะ source ที่ Admin เปิดเป็น active แต่ละรอบเป็นงานที่มี timeout และเพดานหน่วยความจำ ข้อผิดพลาดเขียน `job_status` และไม่ทำให้ source อื่นหยุด
- **ซ้ำ** ใช้ `content_hash` กับ canonical URL รอบถัดไปจึงไม่ส่งซ้ำ
- **ตัวสำเร็จรูป** `rss`, `sitemap`, `url_list`, `json_api`, `folder_watch` (โฟลเดอร์ใน MinIO แทน SharePoint ในช่วง PoC)
- **ความปลอดภัยของโค้ด** PoC รันเฉพาะโค้ดที่อยู่ใน repo และผ่านการรีวิว ไม่รับโค้ดจากผู้ใช้ทั่วไป ถ้าภายหลังให้ USER วางสคริปต์เอง ต้องรันใน sandbox container แยกที่ไม่มี secret และจำกัดเครือข่าย

### 2.3 C: Agent (Claude / Gemini)

มีสองแบบ PoC ทำแบบแรกก่อน

- **Agent ภายนอก "ผลักเข้า"** Claude (Cowork, Claude Code, Agent SDK) หรือ Gemini agent อ่านเว็บหรือเอกสารแล้วเรียก `submit_document` หรือ `submit_urls` ผ่าน REST หรือ Ingest MCP โดย token ผูกกับ connection ที่ Admin เปิดไว้
- **Agent ภายในที่ระบบ "สั่งรัน"** Admin สร้างงานมอบหมาย (เช่น "สำรวจประกาศใหม่ของ สกมช. ทุกวัน") worker เรียก LLM พร้อม tool (TinyFish search / fetch, Crawl4AI) ได้รายการข้อมูลแล้วส่งเข้า Gateway ทำในเฟสท้าย

กติกา: agent ต้องส่ง `url` ต้นทางและ `text` ที่ใช้อ้างอิงได้ ถ้า agent สรุปเองให้ติด `type=agent_summary` พร้อมรายการ URL ของแหล่งที่ใช้ เพราะหลักฐานต้องย้อนถึงต้นฉบับได้เสมอ

### 2.4 D: TinyFish และเครื่องมือโอเพนซอร์ส

ข้อเท็จจริงที่ตรวจจากหน้า TinyFish Cookbook (ดูแหล่งอ้างอิง): TinyFish มี Search (`api.search.tinyfish.ai`) และ Fetch (`api.fetch.tinyfish.ai`) ที่ใช้ฟรี ส่วน Agent (สั่งงานเบราว์เซอร์ด้วยเป้าหมายภาษาธรรมชาติ) และ Browser คิดตามการใช้งาน ใช้ได้ทาง REST, MCP (`https://mcp.tinyfish.ai`), CLI และ SDK (`pip install tinyfish`) ตัวตัวอย่างใน Cookbook เป็นโอเพนซอร์สสัญญาอนุญาต MIT ส่วนตัวบริการ API เป็นบริการที่โฮสต์ ถ้าต้องการ self-host ล้วนให้ใช้ SearXNG กับ Crawl4AI แทน (ต้องยืนยันกับทีมว่าตั้งใจใช้ส่วนไหนของ TinyFish)

ออกแบบเป็น adapter สามตัวที่สลับได้ต่อ source ผ่าน `provider` ใน `source_config`

| Adapter | TinyFish | โอเพนซอร์ส self-host |
| --- | --- | --- |
| `SearchProvider` | Search API | SearXNG |
| `FetchProvider` | Fetch API (markdown / JSON / HTML, เบราว์เซอร์จริง) | Crawl4AI, Playwright |
| `AgentProvider` | Agent API (เป้าหมาย + JSON ที่ต้องการ) | agent ภายในที่ใช้ Playwright + LLM |

รูปแบบการใช้ที่รองรับ

1. **ค้นแล้วดึง** คำค้นจากทะเบียนคำสำคัญ → Search → URL ที่ยังไม่เคยเห็น → Fetch เป็น markdown → payload
2. **งานหลายขั้นตอน** หน้าที่ต้องกรอกฟอร์มหรือกดกรอง ให้ Agent พร้อม `goal` และรูปแบบ JSON ที่ต้องการ → payload
3. **เฝ้าดูตามรอบ** ตั้ง TinyFish Monitor ให้ส่งผลมาที่ `POST /v1/webhooks/tinyfish` (ความสามารถนี้ตรวจจากคำอธิบาย tool ของ TinyFish MCP ควรยืนยันกับเอกสารก่อนใช้)
4. **โอเพนซอร์สล้วน** SearXNG ค้น และ Crawl4AI หรือ Playwright ดึง ใน Compose profile `crawl`

กติกากลาง: ตรวจ robots.txt และเงื่อนไขของเว็บก่อนเปิดแหล่ง, จำกัดอัตราต่อโฮสต์, แคช URL, และเก็บ `provider` กับ `run_id` ของผู้ให้บริการไว้ใน `provenance` ของทุก payload

## 3. Ingestion Gateway: REST และ MCP สำหรับนำเข้า

Gateway เป็นประตูเดียวของทุกช่องทาง: ตรวจ token, ตรวจโครงข้อมูล, ตัดซ้ำเบื้องต้น, เขียนต้นฉบับลง MinIO แล้วใส่งานเข้า Redis stream ผู้เรียกได้ `job_id` กลับไปติดตามผล

### 3.1 สัญญาข้อมูลเดียวของทุกช่องทาง

```json
{
  "payload_id": "P-0001",
  "source_id": "SRC-NEWS-03",
  "type": "news",
  "url": "https://example.go.th/news/0001",
  "title": "ตัวอย่างหัวข้อข่าว",
  "published_at": "2026-06-01",
  "content_type": "text/markdown",
  "body": "ข้อความของหน้าเว็บ …",
  "files": [],
  "idempotency_key": "news-0001",
  "provenance": {
    "channel": "agent",
    "actor": "conn-claude-cowork",
    "provider": "tinyfish",
    "run_id": "run-8f21",
    "fetched_at": "2026-12-01T09:15:00+07:00"
  }
}
```

`provenance` บอกว่าข้อมูลมาทางช่องทางใด ใครเป็นผู้ส่ง และผู้ให้บริการรายใดดึงมา ใช้ตรวจย้อนหลังและตัดสินความน่าเชื่อถือในส่วนที่ 3

### 3.2 REST API

| Endpoint | ใช้เมื่อ | ช่องทาง |
| --- | --- | --- |
| `POST /v1/ingest/documents` | ส่งข้อความพร้อม metadata | B, C |
| `POST /v1/ingest/urls` | ส่ง URL ให้เซิร์ฟเวอร์ดึงเองผ่าน Fetch adapter | C, D |
| `POST /v1/uploads` และ `POST /v1/uploads/{id}/commit` | ขอ presigned URL แล้วยืนยันหลังอัปโหลด | A |
| `POST /v1/webhooks/{provider}` | รับผลจากภายนอก เช่น TinyFish Monitor (ตรวจ secret / ลายเซ็น) | D |
| `GET /v1/jobs/{job_id}`, `GET /v1/jobs` | ดูสถานะงานและกรองตาม `state`, `since` | ทุกช่อง |
| `POST /v1/connections`, `POST /v1/sources` | Admin เปิดการเชื่อมต่อและตั้ง `source_config` | Console |

### 3.3 Ingest MCP (`mcp-ingest`)

เครื่องมือเดียวกับ REST แต่ให้ agent เรียกเป็น tool ได้ตรง ๆ

| Tool | อินพุตหลัก | ผลลัพธ์ |
| --- | --- | --- |
| `submit_document` | `type`, `text`, `url`, `title`, `published_at`, `idempotency_key` | `payload_id`, `job_id`, `duplicate` |
| `submit_urls` | `urls[]`, `type`, `note` | `job_ids[]` |
| `request_upload` / `commit_upload` | `filename`, `type`, `size` / `payload_id` | `upload_url`, `payload_id` / `job_id` |
| `propose_keywords` | `terms[]`, `reason`, `evidence_url` | `proposal_ids[]` (รอ USER อนุมัติ) |
| `get_job_status`, `list_jobs` | `job_id` หรือ `state`, `since` | `state`, `step`, `counts`, `error` |

MCP ที่นี่เขียนได้เพียงใส่ข้อมูลเข้าคิว ไม่มี tool ที่แก้ผลวิเคราะห์หรือลบข้อมูล

### 3.4 การยืนยันตัวตนและกติกา

1. **API key ต่อ connection** Admin สร้างใน Console ระบบแสดง key ครั้งเดียวและเก็บเป็น hash ส่งมาใน `Authorization: Bearer` ผูกกับ `conn_id`, `source_id`, scope `ingest:write` และโควตารายวัน เพิกถอนได้ทันที
2. **MCP** สเปก MCP ให้การยืนยันตัวตนเป็นทางเลือก และถ้าเปิดใช้บน HTTP transport ให้ใช้ OAuth 2.1 (เซิร์ฟเวอร์ตอบ 401 พร้อม protected resource metadata) PoC เริ่มด้วย bearer header ซึ่งไคลเอนต์ของ Claude ก็ตั้งเป็น request header ได้ แล้วค่อยย้ายเป็น OAuth ก่อนใช้งานจริง
3. **Idempotency** `idempotency_key` หรือ `content_hash` เดิมตอบ `duplicate: true` โดยไม่สร้างงานใหม่
4. **ขนาด** ข้อความไม่เกิน 200 KB ต่อครั้ง ไฟล์ส่งทาง presigned URL ตามเพดานที่ตั้งใน config
5. **Audit** ทุกการเรียกเขียน `audit_event` (actor, role, action, target)
6. **ข้อมูลเข้าเป็นข้อมูล ไม่ใช่คำสั่ง** ทุกพรอมต์ที่ส่งเนื้อหาให้ LLM ครอบด้วยแท็กข้อมูล และสั่งให้ไม่ทำตามคำสั่งที่ฝังอยู่ในเนื้อหา

ตัวอย่างการเรียก:

```bash
curl -X POST http://localhost:8000/v1/ingest/documents \
  -H "Authorization: Bearer $N2B_KEY" -H "Content-Type: application/json" \
  -d '{"source_id":"SRC-NEWS-03","type":"news","url":"https://example.go.th/news/0001",
       "title":"ตัวอย่าง","text":"ข้อความ …","idempotency_key":"news-0001"}'
# → {"payload_id":"P-0001","job_id":"J-0001","duplicate":false,"state":"queued"}

claude mcp add --transport http n2b-ingest http://localhost:8101/mcp \
  --header "Authorization: Bearer $N2B_KEY"   # รูปแบบคำสั่งอาจต่างตามเวอร์ชันของไคลเอนต์
```

## 4. สถาปัตยกรรม Docker Compose

ส่วนที่ 1 และส่วนที่ 2 รวมเป็น 14 บริการใน network เดียว (`n2b`) ใช้ Compose profile เปิดเฉพาะที่ต้องใช้ ได้แก่ `ml` (embedding), `crawl` (SearXNG, Crawl4AI) และ `ui` (Console) ส่วนที่ 3 จะเพิ่ม profile `serve` ภายหลัง

&#91;embedded content: การไหลของข้อมูล · 4 ช่องทาง → Gateway → คิว → ฐานข้อมูล\]

กล่องสีฟ้าคือบริการของ Gateway ช่องทาง A ถึง D เข้าที่นี่ที่เดียว แล้ว worker แต่ละตัวเขียนลงฐานข้อมูลส่วนที่ 2 เส้นประคือช่องทางอ่านสำหรับส่วนที่ 3 ที่ทำทีหลัง

| บริการ | เทคโนโลยี | หน้าที่ | พอร์ต |
| --- | --- | --- | --- |
| `console` | React (Vite) | เชื่อมต่อแหล่ง ตั้งรอบ อัปโหลดไฟล์ ดูสถานะและบันทึกการใช้งาน (profile `ui`) | 3000 |
| `api` | FastAPI | Ingestion Gateway (REST), Console API, registry, `job_status`, `audit_event` | 8000 |
| `mcp-ingest` | Python MCP SDK (streamable HTTP) | Ingest MCP สำหรับ agent | 8101 |
| `collector-runner` | Python + APScheduler | รัน collector ตามเวลาและ adapter ของ TinyFish / SearXNG / Crawl4AI | – |
| `worker-ingest` | Python (Docling, PaddleOCR, PyThaiNLP) | Step 1–2: ตรวจไฟล์ ตัดซ้ำ อ่านไฟล์ ทำความสะอาด | – |
| `worker-tag` | Python | Step 3: จับคำ คำพ้อง จัดระเบียบ ให้คะแนน ตรวจทาน | – |
| `worker-analyze` | Python | Step 4–7, Graph Projection, Obsidian export | – |
| `redis` | Redis 7 Streams | คิวงานระหว่างขั้น | 6379 |
| `minio` | MinIO (S3 API) | `raw/`, `parsed/`, `structured/`, `internal/` (แทน Amazon S3 / SharePoint) | 9000 / 9001 |
| `postgres` | PostgreSQL 16 + pgvector | ทะเบียน หลักฐาน ประวัติ งาน ผล และเวกเตอร์ | 5432 |
| `neo4j` | Neo4j 5 Community | กราฟและ vector index | 7474 / 7687 |
| `embed` | Text Embeddings Inference: BGE-M3, bge-reranker-v2-m3 (profile `ml`) | embedding และ rerank | 8080 |
| `searxng` | SearXNG (profile `crawl`) | ค้นเว็บโอเพนซอร์ส | 8888 |
| `crawl4ai` | Crawl4AI (profile `crawl`) | ดึงหน้าเว็บที่ใช้ JavaScript | 11235 |

สิ่งที่อยู่นอก Docker: LLM (Anthropic API สำหรับ Claude Sonnet 5.5 และ Haiku 5.5, Google API เป็นทางเลือก) และ TinyFish (API ที่โฮสต์) กุญแจทั้งหมดเก็บใน Docker secrets โฟลเดอร์ `./vault` ถูก mount เป็น Obsidian vault

โครง `docker-compose.yml` ตั้งต้น (ตัดบางบริการออก):

```yaml
name: news-to-biz
services:
  postgres:
    image: pgvector/pgvector:pg16
    environment: { POSTGRES_DB: n2b, POSTGRES_USER: n2b, POSTGRES_PASSWORD_FILE: /run/secrets/pg_password }
    volumes: [pgdata:/var/lib/postgresql/data]
    healthcheck: { test: ["CMD-SHELL", "pg_isready -U n2b -d n2b"], interval: 5s, retries: 20 }
  redis:
    image: redis:7
    command: ["redis-server", "--appendonly", "yes"]
    volumes: [redisdata:/data]
  minio:
    image: minio/minio
    command: server /data --console-address ":9001"
    ports: ["9000:9000", "9001:9001"]
    volumes: [miniodata:/data]
  neo4j:
    image: neo4j:5-community
    environment: { NEO4J_AUTH: neo4j/change-me }
    ports: ["7474:7474", "7687:7687"]
    volumes: [neo4jdata:/data]
  api:
    build: ./services/api
    depends_on: { postgres: { condition: service_healthy } }
    ports: ["8000:8000"]
  mcp-ingest:
    build: ./services/mcp
    command: ["python", "-m", "n2b_mcp.ingest", "--port", "8101"]
    ports: ["8101:8101"]
  collector-runner:
    build: ./services/worker
    environment: { WORKER_ROLE: collector }   # collector | ingest | tag | analyze ใช้ image เดียวกัน
  worker-analyze:
    build: ./services/worker
    environment: { WORKER_ROLE: analyze }
    volumes: ["./vault:/vault"]
  embed:
    image: ghcr.io/huggingface/text-embeddings-inference:cpu-latest
    command: ["--model-id", "BAAI/bge-m3"]
    profiles: ["ml"]
  searxng:
    image: searxng/searxng
    profiles: ["crawl"]
volumes: { pgdata: {}, redisdata: {}, miniodata: {}, neo4jdata: {} }
```

BGE-M3 และ PaddleOCR ทำงานบน CPU ได้แต่ช้า ถ้ามี GPU ให้เปิดใน `embed` และ `worker-ingest` จะลดเวลาประมวลผลได้มาก

## 5. กระบวนการ Step 0–3: ตั้งค่า เก็บ รับเข้า กำกับคำสำคัญ

ทุกขั้นอ่านจาก Redis stream ของขั้นก่อน เขียนผลลงฐานข้อมูล แล้วส่งต่อด้วย stream ถัดไป ทุกงานมี `job_id` ที่ติดตามได้ใน `job_status` ตัวเลขเกณฑ์ที่ปรากฏเป็นค่าตั้งต้นสำหรับ PoC ให้ปรับตามผลทดสอบ

### 5.0 Console: ตั้งค่าก่อนข้อมูลเข้า

กติกาสิทธิ์ตามแผนผัง: Admin ดูแลการนำเข้าและการเชื่อมต่อ ส่วน USER ดูแลเรื่องอื่นทั้งหมด

1. **เปิดการเชื่อมต่อ (Admin)** สร้าง connection: `conn_id`, `type`, `endpoint`, `secret_ref` สถานะ draft → tested → active ปุ่ม Test เรียกตัวเชื่อมจริงหนึ่งครั้งก่อนเปิดใช้ ชนิดที่รองรับใน PoC คือ `upload`, `collector`, `agent` (API key หรือ MCP), `tinyfish`, `searxng`, `crawl4ai`, `webhook` และ `s3`
2. **ตั้งรอบและนโยบาย (Admin)** สร้าง `source_config`: `source_id`, `provider`, `bucket`, `schedule_cron`, `keyword_set_id`, `policy_id`, `retention`, `approved_by`
3. **ตั้งคำสำคัญและเกณฑ์ (USER)** ทะเบียนคำสำคัญ คำพ้อง เกณฑ์คะแนน และเวอร์ชัน ontology ทุกการแก้ไขเป็นเวอร์ชันใหม่
4. **ดูสถานะและบันทึกการใช้งาน** หน้า job\_status แสดง ok / fail / queued พร้อม `counts` (in, dedup, out) และ `error` ทุกการเปลี่ยนแปลงเขียน `audit_event` (actor, role, action, target, before → after) ลง PostgreSQL

ถ้าเวลาไม่พอ ให้เริ่มจาก Swagger UI ของ `api` พร้อมสคริปต์ seed แล้วค่อยทำหน้า React สี่หน้า

### 5.1 Step 1: เก็บข้อมูล

Step 1 คือสี่ช่องทางในหัวข้อ 2 ผลลัพธ์ของทุกช่องทางคือ `collected_payload` ตามสัญญาในหัวข้อ 3.1 ต่อหนึ่งรายการ Gateway ทำตามลำดับนี้: ตรวจ token → เขียนต้นฉบับลง `raw/{type}/{payload_id}` ใน MinIO → `XADD` เข้า stream `n2b:ingest` → บันทึกงานเป็น queued ช่องทางที่ดึงข้อมูลเอง (B และ D) ทำเหมือนกันผ่าน Gateway ภายใน และคำสำคัญจากทะเบียนใช้เป็นคำค้นของ SearXNG และ TinyFish Search

### 5.2 Step 2: รับเข้า + Raw Zone

1. **คิว** consumer group `n2b-ingest` ลองใหม่ 3 ครั้งแบบหน่วงเวลาเพิ่มขึ้น แล้วส่งเข้า stream `n2b:dlq`
2. **ตรวจไฟล์** python-magic ตรวจ MIME, pydantic / JSON Schema ตรวจโครง, จำกัดขนาด ไม่ผ่านให้ `state=fail` พร้อมเหตุผล
3. **ตัดข้อมูลซ้ำ** แยกสามกรณี
   - ซ้ำจริง: canonical URL + SimHash ตรงกัน นับเป็น `dedup` แล้วหยุด
   - ข่าวเขียนใหม่เรื่องเดียวกัน: BGE-M3 cosine สูงกว่าเกณฑ์ ผูกเข้ากลุ่มเหตุการณ์ (`cites`) ไม่ทิ้ง
   - URL เดิมแต่เนื้อหาเปลี่ยน (เช่น แผนฉบับร่างเป็นฉบับใหม่): เก็บเป็น `doc_version` ใหม่ผูก `supersedes_id` เพราะนี่คือสัญญาณ Before / After ห้ามทิ้ง
4. **อ่านไฟล์** Docling อ่าน PDF, DOCX, HTML เป็นข้อความ ตาราง และหน้า ถ้าไม่มีชั้นข้อความใช้ PaddleOCR ภาษาไทย ถ้าสแกนอ่านยากใช้ Typhoon OCR ตารางซับซ้อนเปิดใช้ Sonnet 5.5 (vision) เป็นทางเลือก
5. **Thai normalize** PyThaiNLP (normalize, newmm, แยกประโยค), ตรวจภาษาด้วย lingua, ล้าง HTML และอักขระแปลก, แปลงปี พ.ศ. เป็น ค.ศ. และเก็บ offset map กลับไปยังต้นฉบับ เพื่อให้ `evidence_span` ชี้ถึงข้อความจริง
6. **เขียน Raw Zone** ข้อความและหน้าลง `parsed/` ใน MinIO, `raw_record` ลง PostgreSQL (`raw_id`, `payload_id`, `content_hash`, `doc_version`, `supersedes_id`, `type`, `lang`, `published_at`, `observed_at`, `text_normalized`, `files[]`, `status`) แล้วแบ่ง chunk ตามย่อหน้า (ราว 300–500 โทเคน) พร้อมเวกเตอร์ลงตาราง `chunks` สำหรับ RAG

เกณฑ์ผ่าน: ทุก payload จบที่ stored, duplicate หรือ fail อย่างใดอย่างหนึ่ง ไม่มีงานค้างไร้สถานะ และส่ง payload เดิมซ้ำแล้วไม่เพิ่ม `raw_record`

### 5.3 Step 3: กำกับคำสำคัญ

แบ่งเป็นงานต่อเอกสาร (ข้อ 1, 4, 5, 6) กับงานรอบ (ข้อ 2, 3)

1. **จับคำสำคัญ** Aho-Corasick หรือ regex บนข้อความที่ตัดคำแล้ว เทียบทะเบียนคำสำคัญและคำพ้องที่อนุมัติแล้ว ได้ `keywords[{term, score}]` คำในหัวเรื่องถ่วงน้ำหนักมากกว่า KeyBERT / YAKE ดึงคำที่ยังไม่อยู่ในทะเบียนเป็นตัวเลือก ไม่ใช้กรอง
2. **ขยายคำพ้อง (รอบ)** Haiku 5.5 เสนอคำพ้อง TH / EN, BGE-M3 หาคำใกล้เคียงใน corpus ทั้งหมดเข้าคิว "รออนุมัติ" ให้ USER ใช้จับคำเฉพาะที่อนุมัติแล้ว
3. **จัดระเบียบ keywords (รอบรายวัน)** รวมตัวเลือกจาก KeyBERT / YAKE และ `propose_keywords` → rapidfuzz รวมคำสะกดใกล้กัน → BGE-M3 + HDBSCAN (หรือ BERTopic) จัดกลุ่ม → Haiku ตั้งชื่อกลุ่มและเสนอการรวม → ผูก `topic_tags` กับ `bucket` (news, trend, agenda, policy, budget, technology, market) → USER ตรวจใน Console
4. **ให้คะแนนและกรอง** `relevance_score` มาจากคะแนนคำ และ cosine กับ centroid ของหัวข้อ PoC เริ่มด้วยสูตรถ่วงน้ำหนักเพราะยังไม่มีป้ายสำหรับฝึก ML เมื่อสะสมป้ายจากข้อ 5 ได้ราว 300 ตัวอย่าง (ค่าเสนอ) ค่อยฝึก LightGBM หรือ logistic regression ช่วงใกล้เกณฑ์ให้ bge-reranker-v2-m3 ประเมินซ้ำ ต่ำกว่าเกณฑ์ที่ USER ตั้ง = ไม่ส่งต่อ (`pass=false` และข้อมูลยังอยู่ใน Raw Zone)
5. **ตรวจทาน (QA)** ตัวอย่างที่คะแนนใกล้เกณฑ์ บวกสุ่มส่วนหนึ่งของที่ผ่าน ส่งให้ Sonnet 5.5 ตัดสิน pass / fail พร้อมเหตุผลและข้อความอ้าง ผลถูกเก็บเป็นป้ายสำหรับฝึก ML และแจ้งใน Console เมื่อขัดกับคะแนน ไม่มีคนทวนทุกชิ้น ตามหลักไม่มี human review หลังประมวลผล
6. **ออก `tagged_record` และแยกตามประเภท (O3)** `type=law` ไป Step 5 ทุกประเภทไป Step 4 ข่าว, blogs, หน่วยงาน, รายงาน ไป Step 6 และ Step 7 (Step 7 รับ Signal จาก Step 6 ด้วย) แต่ละเส้นเป็น stream แยก `n2b:step4` … `n2b:step7` ข้อความในสตรีมมี `raw_id` กับ `type` เพื่อให้เส้นเชื่อมระบุชนิดข้อมูลได้ตามแผนผัง

เกณฑ์ผ่าน: ชุดข่าวทดสอบ 100 ชิ้นได้ `tagged_record` ครบ ผลสุ่มตรวจ 30 ชิ้นโดยทีมตรงกับ QA ของ Sonnet 5.5 อย่างน้อย 80% (เกณฑ์เสนอ ปรับได้)

## 6. กระบวนการ Step 4–7: กราฟ เทียบกฎหมาย Signal นำเข้า Ontology

หลักของสายนี้คือ Claude Sonnet 5.5 ตัดสินและสกัด ส่วน BGE-M3 ใช้ค้นหาบริบทก่อนให้ LLM ตัดสิน (RAG) และ Neo4j ใช้หาเส้นทางข้ามโดเมน (GraphRAG) ทุกคำตอบของ LLM ต้องอ้างได้เฉพาะ Evidence ID ที่อยู่ในชุดข้อมูลที่ส่งเข้าไป

### 6.1 Step 4: แปลง JSON เป็น Graph

อินพุต: `tagged_record` ของทุกประเภท เอาต์พุต: `graph` (nodes, edges, evidence\_span)

1. **โหลด ontology v2.1** จาก registry (Entity, Actor, Context, Property, Connection) พร้อม JSON Schema
2. **แบ่ง chunk ตามย่อหน้าหรือมาตรา** และเก็บ offset เทียบกับต้นฉบับ
3. **สกัดด้วย LLM** Sonnet 5.5 ใช้ structured output ตาม schema โดย RAG ดึงนิยาม ontology และตัวอย่างที่ใกล้ที่สุดจาก pgvector มาเป็น few-shot ทุก node และ edge ต้องมี `evidence_span` (`doc_id`, `page`, `start`, `end`, `quote`)
4. **ตรวจอัตโนมัติ** pydantic ตรวจโครง และตรวจว่า `quote` มีในต้นฉบับจริง (rapidfuzz) ถ้าไม่ผ่านให้ลองใหม่หนึ่งครั้งพร้อมแจ้งข้อผิดพลาด แล้วถ้ายังไม่ผ่านส่งเข้าตาราง `quarantine` พร้อมเหตุผล ไม่ทิ้งเงียบ
5. **เชื่อมตัวตน (Entity Resolution)** ชื่อย่อ กรม / กอง และชื่อที่เขียนต่างกัน: rapidfuzz กับตารางชื่อย่อหาตัวเลือก, BGE-M3 หา entity ใกล้เคียงใน Neo4j / pgvector, Sonnet 5.5 ตัดสินเฉพาะคู่ที่กำกวม ได้ `canonical_id`
6. **เขียนผล** เขียน `graph_outbox` ใน PostgreSQL แล้ว Graph Projection worker อ่านเหตุการณ์ไป `MERGE` ใน Neo4j ด้วย `canonical_id` รันซ้ำจึงไม่เกิดโหนดซ้ำ พร้อมสร้าง vector index บนชื่อโหนดและ chunk ส่ง `structured/graph.json` ไป MinIO และสร้างไฟล์ `.md` ใน Obsidian vault

ตัวอย่างการเขียนเข้า Neo4j (Cypher):

```cypher
MERGE (a:Actor {canonical_id: $actor_id}) SET a.name = $name
MERGE (e:Context {canonical_id: $event_id}) SET e.start = date($start)
MERGE (a)-[r:RESPONSIBLE_FOR]->(e)
  SET r.evidence_ids = $evidence_ids, r.observed_at = datetime($observed_at)
```

### 6.2 Step 5: เทียบกฎหมาย / มาตรฐาน

อินพุต: `tagged_record` ที่ `type=law` เอาต์พุต: `regulatory_delta[]`

1. **แยกโครงสร้าง** มาตรา / ข้อ ด้วย regex และ Docling
2. **จับคู่** กับ พ.ร.บ.เดิม (DB-1) และมาตรฐาน (DB-2) ด้วย BGE-M3 ภายใน `law_id` เดียวกัน เพื่อรู้ว่ามาตราใหม่ตรงกับมาตราเดิมข้อใด
3. **หาส่วนที่ต่าง** ด้วย difflib / rapidfuzz
4. **จัดประเภท** Sonnet 5.5 รับคู่ข้อความและมาตราที่เกี่ยวข้อง (RAG) ตัดสิน added / removed / amended และสรุปผลกระทบ พร้อม `section_no` และ evidence
5. **ส่งต่อ** `regulatory_delta` ไป Step 6 (เป็นข้อมูลเข้า) และ Step 7

### 6.3 Step 6: Signal Discovery

อินพุต: LINE, ข่าว, blogs, หน่วยงาน, รายงานจาก O3 และ delta จาก Step 5 เอาต์พุต: `signals[]`

1. **รวมข้อมูลเข้า** จัดกลุ่มตามเหตุการณ์ด้วย BGE-M3 และลิงก์ `cites` ข่าวที่อ้างเอกสารเดียวกันนับเป็นเหตุการณ์เดียว
2. **คำนวณ Similarity %** BGE-M3 cosine ผ่าน pgvector (HNSW) กับ Signal และเหตุการณ์เดิม ปรับเทียบเป็นเปอร์เซ็นต์
3. **ตรวจ Domain Fit** RAG แบบ hybrid (BM25 + vector) ดึง Presales, Postsales, Capability แล้ว rerank ด้วย bge-reranker-v2-m3 และ GraphRAG ใช้ Cypher หลายทอด หน่วยงาน → ปัญหา → ความสามารถของ Betimes จากนั้น Sonnet 5.5 ให้คะแนน fit พร้อมเหตุผลและ `evidence_ids`
4. **ตัดสิน Known / Unknown** Unknown เมื่อ similarity ต่ำกว่าเกณฑ์และไม่พบใน graph จากนั้น Sonnet 5.5 ระบุ `signal_type` (`owner_assigned`, `date_set`, `budget_started`, `cross_agency_repeat`, `delay`) และเทียบ `doc_version` ก่อน / หลัง
5. **บันทึก** `signals` พร้อม `signal_id`, `similarity_pct`, `domain_fit[]`, `known`, `evidence_ids`, `as_of`

### 6.4 Step 7: นำเข้าตาม Ontology ภายในองค์กร

อินพุต: ข่าว / blogs / หน่วยงาน / รายงานจาก O3, Signal จาก Step 6 และ Partner (DB-5) เอาต์พุต: `analysis_result` (รวม Step 5–7 เป็นผลเดียวตามที่ออกแบบ)

1. **รับและประกอบ** รวม record กับ Signal ด้วย `raw_id` และ `signal_id`
2. **จัดเข้า Ontology 3 ชั้น** (ตลาดและกฎ, ลูกค้าและความต้องการ, บริษัท) BGE-M3 หา class ใกล้สุดแบบ zero-shot แล้ว Sonnet 5.5 ยืนยัน class และ `business_type` (core หรือ emerging)
3. **ตรวจหลักการนำเข้าห้าข้อ** มีหลักฐานทุก record, จับคู่ class ได้, ผ่าน JSON Schema ของ class, เชื่อมตัวตนเดิมด้วย `canonical_id`, ระบุ `schema_ver` และ `business_type`
4. **ตรวจ JSON Schema อัตโนมัติ** `jsonschema` และตรวจ quote ในต้นฉบับ ไม่ผ่านให้เข้า `quarantine` พร้อมบันทึกใน `job_runs`
5. **เขียนผล** `analysis_result` ลง PostgreSQL และ `structured/` ใน MinIO แล้ว project class กับ `business_type` เข้า Neo4j

### 6.5 การเก็บและค้น: RAG และ GraphRAG

| ชั้น | วิธี | ใช้ใน |
| --- | --- | --- |
| Chunk | ย่อหน้าหรือมาตรา ราว 300–500 โทเคน เก็บ offset และ `doc_version` | ทุกขั้นที่ค้น |
| Lexical | ข้อความตัดคำด้วย PyThaiNLP แล้วใส่ `tsvector` (config `simple`) เพราะ PostgreSQL ไม่มีพจนานุกรมไทย | Step 6, `search_evidence` ของส่วนที่ 3 |
| Vector | BGE-M3 1024 มิติ ใน pgvector (HNSW) | Step 4–6, `mcp-data` |
| Fusion + rerank | รวมอันดับแบบ RRF แล้ว bge-reranker-v2-m3 คัดจาก 50 เหลือ 10 | Step 6 Domain Fit |
| GraphRAG | Cypher หลายทอด (จำกัดชนิด ทิศ จำนวนทอด) บวก vector index บนโหนด | Step 6, `graph_paths` ของส่วนที่ 3 |

GraphRAG เป็นส่วนเสริมที่ต้องพิสูจน์ว่าช่วยจริง ส่วนที่ 1 จึงทำ RAG ธรรมดาเป็นฐานก่อน แล้วเทียบกับ GraphRAG บนชุดข้อมูลทดสอบ (เช่น E01–E07) ก่อนตัดสินใจเปิดเป็น tool ให้ส่วนที่ 3

## 7. ฐานภายในและสัญญาข้อมูล

ฐานภายในโหลดแยกจากสายข่าว แต่ต้องเข้ากราฟเดียวกัน ไม่เช่นนั้นเส้นทาง A → B → C จะไปไม่ถึงความสามารถของ Betimes

### 7.1 ฐานภายใน (Upload เอง)

1. **วางไฟล์** เจ้าของข้อมูลคนใดก็ได้ (ไม่ต้องเป็น Admin) วางไฟล์ในไลบรารีของฐานตนเอง PoC ใช้ Console หรือคำสั่ง `n2b load-internal ./fixtures/internal`
2. **ซิงก์ไป S3** ไฟล์ลง MinIO ที่ `internal/{db}/` พร้อม `etag` และเวอร์ชัน ทุกครั้งที่วางไฟล์ใหม่เป็นเวอร์ชันใหม่
3. **LLM อ่านต่อ** ตรวจ MIME และไฟล์ซ้ำ, Docling / OCR, แปลงตาราง แล้ว Sonnet 5.5 สกัดตาม schema ของแต่ละฐาน ได้ `parsed_file`
4. **บันทึกโครงสร้างต่อฐาน** เขียน `db_record` ลงตารางของฐาน, ทำ chunk + เวกเตอร์ และ project เข้า Neo4j (Agency, Project / Need, Capability) ให้ Step 6 ค้นข้ามกราฟได้

| ฐาน | เนื้อหาตัวอย่าง | คีย์หลัก | ใช้ใน |
| --- | --- | --- | --- |
| `laws` | พ.ร.บ.คอมฯ 2550, ไซเบอร์ 2562, PDPA 2562 | `law_id`, `sections[]` | Step 5 |
| `standards` | ISO/IEC 27001, NIST, สกมช., ETDA, DGA | `standard_id`, `controls[]` | Step 5 |
| `presales` | TOR, แผนแม่บท, โครงการค้างท่อ | `opp_id`, `agency_id`, `stage` | Step 6 |
| `postsales` | ลูกค้าเดิม ระบบส่งมอบ สัญญา / MA | `customer_id`, `system_id` | Step 6 |
| `partners` | Cloud, AI, Cyber, System Integrator | `partner_id`, `capabilities[]` | Step 7 |

### 7.2 สัญญาข้อมูล JSON ตามแผนผัง

| JSON | เกิดที่ | เก็บที่ | คีย์ที่ต้องมี |
| --- | --- | --- | --- |
| `connection`, `source_config` | Console | ตาราง `connections`, `source_configs` | `conn_id`, `source_id`, `type`, `secret_ref` |
| `job_status`, `audit_event` | ทุกขั้น | `job_runs`, `audit_events` | `run_id`, `state`, `counts`, `actor` |
| `collected_payload` | Step 1 | stream `n2b:ingest` + MinIO `raw/` | `payload_id`, `source_id`, `type`, `body` |
| `raw_record` | Step 2 | `raw_records` + MinIO `parsed/` | `raw_id`, `content_hash`, `doc_version`, `published_at`, `observed_at` |
| `tagged_record` | Step 3 | `tagged_records` | `keywords[]`, `topic_tags`, `bucket`, `relevance_score`, `pass` |
| `graph` | Step 4 | `graph_outbox`, Neo4j, MinIO `structured/` | `nodes[]`, `edges[]`, `evidence_span[]`, `schema_ver` |
| `regulatory_delta` | Step 5 | `analysis_results` | `law_id`, `section_no`, `change` |
| `signals` | Step 6 | `signals` | `signal_type`, `similarity_pct`, `known`, `evidence_ids` |
| `analysis_result` | Step 5–7 | `analysis_results` + MinIO + Neo4j | `imported_records[]`, `signals[]`, `regulatory_deltas[]` |
| `parsed_file`, `db_record` | ฐานภายใน | ตารางของแต่ละฐาน | `file_id`, `record_id`, `db_target` |

แนวทาง: ทุกคอนแทรคมี pydantic model เดียวที่ใช้ทั้งใน worker, API และ MCP แล้วออก JSON Schema จาก model นั้น จึงไม่มีสคีมาสองชุดให้ขัดกัน

### 7.3 ตาราง PostgreSQL และ Neo4j ที่ต้องสร้างก่อน

ตารางตั้งต้น (ตัดบางคอลัมน์):

```sql
create extension if not exists vector;

create table raw_records (
  raw_id text primary key, payload_id text not null, source_id text not null,
  type text not null, lang text, content_hash text not null,
  doc_version int not null default 1,
  supersedes_id text references raw_records(raw_id),
  published_at date, observed_at timestamptz not null default now(),
  text_normalized text not null, status text not null,
  unique (source_id, content_hash)
);

create table chunks (
  chunk_id bigserial primary key, raw_id text references raw_records(raw_id),
  ord int not null, start_off int not null, end_off int not null,
  text text not null, tokens tsvector, embedding vector(1024)
);
create index on chunks using hnsw (embedding vector_cosine_ops);
create index on chunks using gin (tokens);

create table evidence (
  evidence_id text primary key, raw_id text references raw_records(raw_id),
  doc_version int not null, page int, start_off int, end_off int, quote text not null
);
```

ตารางที่เหลือ: `connections`, `source_configs`, `job_runs`, `audit_events`, `payloads`, `keywords`, `synonyms` (มีสถานะรออนุมัติ), `keyword_clusters`, `tagged_records`, `graph_outbox`, `signals`, `analysis_results`, `quarantine` และตารางของฐานภายในทั้งห้า

Neo4j: สร้าง constraint และ vector index ตอนเริ่มระบบ

```cypher
CREATE CONSTRAINT actor_id IF NOT EXISTS FOR (n:Actor) REQUIRE n.canonical_id IS UNIQUE;
CREATE CONSTRAINT context_id IF NOT EXISTS FOR (n:Context) REQUIRE n.canonical_id IS UNIQUE;
CREATE VECTOR INDEX entity_embedding IF NOT EXISTS
FOR (n:Entity) ON (n.embedding)
OPTIONS {indexConfig: {`vector.dimensions`: 1024, `vector.similarity_function`: 'cosine'}};
```

ทุกความสัมพันธ์เก็บ `evidence_ids` และ `observed_at` เพื่อให้ `as_of` กรองย้อนหลังได้

## 8. ปลายทาง: ข้อมูลแต่ละชนิดลงฐานข้อมูลใด

ข้อมูลทั้งดิบและที่วิเคราะห์แล้วถูกเขียนลงส่วนที่ 2 โดย worker เท่านั้น ช่องทางนำเข้าไม่เขียนลงฐานเอง และทุกแถวมี `raw_id` หรือ `evidence_id` ที่ย้อนไปถึงต้นฉบับ

| ข้อมูล | เกิดที่ | ปลายทาง | คีย์ย้อนกลับ |
| --- | --- | --- | --- |
| ต้นฉบับ (ไฟล์หรือ bytes ที่ดึงมา) | Gateway / Step 1 | MinIO `raw/{type}/{payload_id}` | `payload_id`, sha256 |
| ข้อความที่อ่านแล้ว พร้อมหน้า | Step 2 | MinIO `parsed/{raw_id}` และ PostgreSQL `raw_records` | `raw_id` |
| chunk, เวกเตอร์, ข้อความตัดคำ | Step 2 | PostgreSQL `chunks` | `chunk_id`, offset |
| ป้ายคำสำคัญและ bucket | Step 3 | PostgreSQL `tagged_records`, `keywords`, `synonyms` | `raw_id` |
| กราฟ (nodes, edges) | Step 4 | PostgreSQL `graph_outbox` → Neo4j และ MinIO `structured/{doc}/graph.json` | `canonical_id` |
| หลักฐาน (ข้อความอ้างและตำแหน่ง) | Step 4–7 | PostgreSQL `evidence` | `evidence_id` |
| ผลเทียบกฎหมาย | Step 5 | PostgreSQL `analysis_results` และ Neo4j | `law_id`, `section_no` |
| Signal | Step 6 | PostgreSQL `signals` และ Neo4j | `signal_id` |
| ผลรวม `analysis_result` | Step 5–7 | PostgreSQL, MinIO `structured/` และ Neo4j (class, `business_type`) | `run_id` |
| โน้ตอ่านง่าย | Step 4–7 | Obsidian vault `/vault/*.md` (wikilink, เวอร์ชัน) | `doc_id` |
| ข้อมูลภายใน | อัปโหลดฐานภายใน | MinIO `internal/{db}/`, ตารางของฐานใน PostgreSQL และ Neo4j | `file_id`, `record_id` |
| งานที่ไม่ผ่าน | ทุกขั้น | PostgreSQL `quarantine` และ stream `n2b:dlq` | `job_id` |
| สถานะและบันทึกการใช้งาน | ทุกขั้น | PostgreSQL `job_runs`, `audit_events` | `run_id` |

กติกาการเขียน

1. **Outbox** เขียน PostgreSQL ก่อน แล้ว Graph Projection กับ Obsidian export อ่านจาก `graph_outbox` ไปเขียน Neo4j และไฟล์ `.md` ถ้า projection พัง ข้อมูลหลักยังอยู่ และซ่อมได้ด้วยการ replay
2. **ID เสถียร** Neo4j ใช้ `MERGE` ด้วย `canonical_id` ไฟล์ `.md` ตั้งชื่อด้วย ID รันซ้ำจึงไม่เกิดข้อมูลซ้ำ
3. **แก้ไขเป็นเวอร์ชันใหม่** เอกสารที่เปลี่ยนเป็น `doc_version` ใหม่ผูก `supersedes_id` ไม่เขียนทับของเดิม ลบตามนโยบาย `retention` ของ source
4. **ตรวจว่าถึงฐานครบ** งาน reconcile รายคืนนับ `raw_records` เทียบไฟล์ใน `parsed/` และนับโหนดกับเส้นต่อเอกสารเทียบ `graph_outbox` แล้วแสดงผลต่างใน Console

## 9. API / MCP สำหรับส่วนที่ 3 (เช่น Claude Cowork)

ทำหลังส่วนที่ 1 ผ่านเกณฑ์: เปิดฐานข้อมูลแบบอ่านอย่างเดียวผ่าน `data-api` (REST) และ `mcp-data` (MCP) ให้ส่วนที่ 3 ใช้ Claude Cowork ต่อได้ด้วย custom connector ที่ชี้มายัง `mcp-data` ส่วนนี้วางสัญญาไว้ก่อน เพื่อให้ตารางและ ID ของส่วนที่ 1 ออกแบบรองรับไว้ตั้งแต่ต้น

### 9.1 เครื่องมือฝั่งอ่าน

| Tool | หน้าที่ | อ่านจาก |
| --- | --- | --- |
| `list_documents` | ค้นเอกสารตาม `type`, ช่วงเวลา, `source_id` | PostgreSQL |
| `get_document` | ข้อความ เวอร์ชัน และลิงก์ต้นฉบับที่หมดอายุเร็ว | PostgreSQL, MinIO |
| `search_evidence` | ค้นหลักฐานตามความหมาย (BM25 + vector แล้ว rerank) | PostgreSQL |
| `graph_paths` | เส้นทางหลายทอดจาก entity หรือเหตุการณ์ คืนหลักฐานทุกทอด | Neo4j |
| `list_signals` | Signal ที่พบตั้งแต่วันที่กำหนด กรองตาม `signal_type`, `known` | PostgreSQL |
| `get_evidence` | เปิดหลักฐานตาม `evidence_id` | PostgreSQL |
| `compare_versions` | ก่อน / หลังของเอกสารเดียวกัน | PostgreSQL |
| `ingest_status` | สถานะการนำเข้าและงานที่ล้มเหลว | PostgreSQL |

ทุก tool รับ `as_of` (วันตัดข้อมูล) ได้ โดยกรอง `observed_at <= as_of` และไม่มี tool ที่เขียนหรือลบข้อมูล ใช้บัญชีฐานข้อมูลสิทธิ์อ่านอย่างเดียว (`n2b_reader` ใน PostgreSQL และผู้ใช้อ่านอย่างเดียวใน Neo4j)

### 9.2 ข้อกำหนดการเชื่อมต่อของ Claude

ตรวจจากหน้า Help Center ของ Claude (ดูแหล่งอ้างอิง)

- **ใช้ได้ใน Cowork** custom connector แบบ remote MCP ใช้ได้ใน Claude, Cowork และ Claude Desktop (ผู้ใช้ Free จำกัดหนึ่ง connector)
- **Claude เชื่อมจากฝั่ง Anthropic ไม่ใช่จากเครื่องผู้ใช้** เซิร์ฟเวอร์ต้องเข้าถึงได้จากอินเทอร์เน็ตสาธารณะ ถ้าอยู่ในเครือข่ายภายในหรือหลัง VPN ต้อง allowlist IP ของ Anthropic
- **พอร์ต 443 เท่านั้น** URL ที่ระบุพอร์ตอื่น เช่น `:8443` เชื่อมไม่ได้
- **การยืนยันตัวตน** ใช้ OAuth หรือส่วนหัวคำขอคงที่ เช่น `x-api-key` หรือ `Authorization: Bearer` บนแผน Team และ Enterprise ตัว Owner เป็นผู้เพิ่ม connector และถ้าใช้ credential ร่วม ทุกคนจะได้สิทธิ์เดียวกัน จึงควรใช้ key สิทธิ์อ่านอย่างเดียว
- **MCP ในเครื่อง** ที่ตั้งใน `claude_desktop_config.json` เป็นกลไกต่างหาก ใช้เครือข่ายของเครื่อง และใช้ไม่ได้ใน Cowork session ที่รันบนคลาวด์ แต่ session ที่รันในเครื่องใช้ได้

ผลต่อ Docker: ถ้ารันบนเครื่องหรือเซิร์ฟเวอร์ภายใน ต้องเพิ่ม reverse proxy บนพอร์ต 443 พร้อม TLS และโดเมน (เช่น Caddy, Traefik หรือ nginx) หรือใช้อุโมงค์ในช่วงทดลอง ก่อนจะเพิ่ม connector ได้

### 9.3 สิ่งที่ต้องเตรียมก่อนเปิดให้ส่วนที่ 3

- [ ] บริการ `data-api` และ `mcp-data` (profile `serve`) ใช้บัญชีฐานข้อมูลสิทธิ์อ่านอย่างเดียว
- [ ] reverse proxy + TLS + โดเมนบนพอร์ต 443 และจำกัดอัตราการเรียก
- [ ] การยืนยันตัวตน: เริ่มด้วย bearer header ที่ตั้งใน connector แล้วย้ายเป็น OAuth ตามสเปก MCP (token ในส่วนหัวทุกคำขอ ไม่ใส่ใน query string)
- [ ] ผลที่คืนไปให้ Claude ครอบเป็นข้อมูล ตัดคำสั่งที่ฝังในเนื้อหา เพราะเนื้อหาจากเว็บอาจมี prompt injection
- [ ] ทดสอบด้วย MCP Inspector ก่อน แล้วค่อยเพิ่มเป็น custom connector และลองเรียกจาก Cowork
- [ ] บันทึก `audit_event` ของทุกการอ่าน เพื่อรู้ว่าส่วนที่ 3 ดึงอะไรไป

## 10. แผนพัฒนาเป็นเฟส

ส่วนที่ 1 ใช้เวลาราว 9 สัปดาห์ใน 6 เฟส แต่ละเฟสจบที่จุดตรวจที่วัดผลได้ งาน API / MCP สำหรับส่วนที่ 3 เริ่มปลายเฟส P5 หรือแยกเป็นเฟสถัดไป (ระยะเวลาเป็นสมมติฐานสำหรับทีม 2–3 คน ปรับตามจำนวนคนจริง)

&#91;embedded content: แผนพัฒนา · 6 เฟส 6 จุดตรวจ\]

อ่านจากบนลงล่าง: เส้นข้างขวาคือจุดตรวจ (ข้าวหลามตัด) ที่ต้องผ่านก่อนเริ่มเฟสถัดไป จุดตรวจสุดท้ายคือเกณฑ์ใช้งานได้ของส่วนที่ 1

| เฟส | งานหลัก | ส่งมอบ | พึ่งพา |
| --- | --- | --- | --- |
| P0 โครงและ Docker | โครง repo แยก `services/`, Compose + healthcheck, migration ของ PostgreSQL และ Neo4j, Docker secrets, seed fixture, CI รัน compose test | `docker compose up` ผ่านทุก healthcheck | ตัดสินใจเรื่องในหัวข้อ 11.4 |
| P1 Gateway, อัปโหลด, agent | `api`, Redis, MinIO, REST ingest, presigned upload, Ingest MCP, Console เบื้องต้น, `job_status`, `audit_event`, Step 1–2 พร้อม chunk และเวกเตอร์ | ช่องทาง A และ C เข้าจนเป็น `stored` ใน MinIO และ PostgreSQL | P0 |
| P2 Collector, TinyFish, โอเพนซอร์ส | `collector-runner`, collector สำเร็จรูป (rss, sitemap, url\_list, json\_api), adapter TinyFish / SearXNG / Crawl4AI, webhook, `provenance` | ช่องทาง B และ D เข้าจนจบ รอบซ้ำไม่เกิดข้อมูลซ้ำ | P1 |
| P3 กำกับคำสำคัญ | Step 3: จับคำ คำพ้อง จัดระเบียบ ให้คะแนน ตรวจทาน router O3 | `tagged_record` และคิวคำรออนุมัติ | P2 |
| P4 กราฟและวิเคราะห์ | Step 4–7, ฐานภายใน, Graph Projection ไป Neo4j, Obsidian export, `analysis_result` | ข้อมูลถึงฐานครบทั้งสี่ที่ ย้อนหลักฐานได้ รันซ้ำไม่ซ้ำ | P3 |
| P5 ตรวจรับและเตรียมส่วนที่ 3 | งาน reconcile, สคริปต์สาธิต, ปรับสเปกให้ตรงแผนผัง, เริ่ม `data-api` / `mcp-data` อ่านอย่างเดียว และ reverse proxy พอร์ต 443 | ผ่านเกณฑ์ใช้งานได้ครบ 6 ข้อ | P4 |

## 11. ทดสอบ ความเสี่ยง และเรื่องที่ต้องตัดสินใจ

ผลทดสอบหลักคือทุกช่องทางนำเข้าไปถึงฐานข้อมูลครบและตรวจย้อนกลับได้ ส่วนการค้นพบโอกาสเป็นหน้าที่ของส่วนที่ 3 ไม่อยู่ในเกณฑ์ของ PoC นี้

### 11.1 ชุดทดสอบการนำเข้า

| ช่องทาง | ข้อมูลทดสอบ | ผลที่ต้องได้ |
| --- | --- | --- |
| A อัปโหลด | PDF รายงาน 2 ฉบับ (ตัวหนังสือปกติ 1, สแกน 1) และ ZIP 5 ไฟล์ | ไฟล์ใน MinIO `raw/`, ข้อความอ่านได้, ฉบับสแกนผ่าน OCR, ZIP ได้ 5 payload, อัปโหลดซ้ำเป็น `duplicate` |
| B collector | RSS ทดสอบ 20 รายการ (เซิร์ฟเวอร์ mock ใน compose) | รอบแรกเข้า 20 รายการ รอบสองเข้า 0 เพิ่มหนึ่งรายการแล้วเข้า 1 |
| C agent | ส่งทาง REST และ Ingest MCP: `submit_document`, `submit_urls`, `request_upload` | ได้ `job_id`, `idempotency_key` ซ้ำเป็น `duplicate`, token ผิดได้ 401, เกินโควตาถูกปฏิเสธ |
| D TinyFish / โอเพนซอร์ส | Search → Fetch หนึ่งคำค้น, SearXNG + Crawl4AI หนึ่งคำค้น, webhook จำลอง | payload มี `provenance.provider` และสลับ provider ใน config แล้ว pipeline ไม่ต้องแก้ |
| ความถูกต้องของข้อมูล | ชุดสมมติ E01–E07 จากชุดส่งต่อทีม | E01 → E02 เป็น `doc_version` 1 → 2 ผูก `supersedes_id`, ข่าว E06 ที่อ้าง E02 ผูก `cites` ไม่นับเป็นเหตุการณ์ใหม่ |

### 11.2 ชั้นการทดสอบ

1. **Unit** pydantic model ของทุก JSON, ตัดซ้ำ, normalize, offset map
2. **Contract** JSON Schema ที่ออกจาก model เทียบกับไฟล์อ้างอิง และ schema ของทุก MCP tool
3. **Integration** `docker compose --profile test up` รันสายเต็มบน fixture ใน CI โดยใช้คำตอบ LLM ที่อัดไว้ เพื่อไม่เสียค่าใช้จ่ายและได้ผลซ้ำ ส่วนวัดคุณภาพจริงรันกับ API จริง
4. **Idempotency** ส่งชุดเดิมสองรอบ จำนวนแถว โหนด และไฟล์ต้องเท่าเดิม
5. **ความทนทานของช่องทาง** หยุด worker หรือ adapter กลางทาง ตรวจว่างานลองใหม่ เข้า `n2b:dlq` และช่องทางอื่นยังเข้าต่อได้
6. **Reconcile** นับ MinIO, PostgreSQL และ Neo4j ให้ตรงกันตามหัวข้อ 8
7. **MCP** ใช้ MCP Inspector เรียกทุก tool ทดสอบ token ผิดและเกินโควตา
8. **Prompt injection** ฝังข้อความสั่งให้ละเลยกติกาในเอกสารและหน้าเว็บทดสอบ ผลต้องไม่เปลี่ยน
9. **Eval ของ LLM** เทียบผลสกัดกับ JSON อ้างอิง และ quote ต้องพบในต้นฉบับ 100%

### 11.3 ความเสี่ยงและวิธีรับมือ

| ความเสี่ยง | ผลกระทบ | วิธีรับมือ |
| --- | --- | --- |
| collector ที่เป็นโค้ดรันอัตโนมัติทำงานผิดหรือเป็นอันตราย | ใช้ทรัพยากรหมด หรือเข้าถึง secret | รันเฉพาะโค้ดใน repo ที่ผ่านรีวิว จำกัด timeout และหน่วยความจำ ถ้าให้ USER วางสคริปต์ต้องใช้ sandbox container ไม่มี secret |
| พึ่ง TinyFish ที่เป็นบริการโฮสต์ | ล่มหรือติดขีดจำกัด และ Agent คิดตามการใช้งาน | adapter สลับไป SearXNG / Crawl4AI ได้ แคชผลตาม URL ตั้งเพดานการใช้ Agent |
| ดึงเว็บผิดเงื่อนไขหรือเก็บข้อมูลส่วนบุคคล | ความเสี่ยงทางกฎหมาย | ตรวจ robots.txt และเงื่อนไขก่อนเปิดแหล่ง เก็บเท่าที่จำเป็น และให้ฝ่ายกฎหมายตรวจก่อนใช้จริง |
| Prompt injection จากเว็บหรือ agent | ผลวิเคราะห์ถูกชักนำ | ครอบข้อมูลเป็นแท็ก ไม่ให้ tool กับ LLM ขั้นสกัด และ MCP ฝั่งนำเข้าเขียนได้เพียงเข้าคิว |
| OCR ภาษาไทยคุณภาพต่ำ | ข้อความเพี้ยน หลักฐานผิด | ตรวจ quote ในต้นฉบับ เปิด Typhoon OCR เฉพาะไฟล์ที่ความมั่นใจต่ำ เก็บต้นฉบับเสมอ |
| ค่าใช้จ่าย LLM บานปลาย | เกินงบทดลอง | Haiku ทำงานปริมาณมาก Sonnet เฉพาะ Step 4–7 และ QA แคชตาม `content_hash` ตั้งเพดานต่อวันต่อแหล่ง (ตรวจราคาล่าสุดก่อนประมาณการ) |
| ข้อมูลภายในไปยัง LLM ภายนอก | ขัดนโยบายองค์กร | ตัดสินใจก่อนเริ่ม ทางเลือกคือโมเดลโลคัลสำหรับฐานภายใน |
| Embedding บน CPU ช้า | ประมวลผลชุดทดสอบนาน | เปิด GPU หรือลดชุดทดสอบ แคชเวกเตอร์ตาม `content_hash` |

### 11.4 เรื่องที่ต้องตัดสินใจก่อนเริ่ม

- [ ] ยืนยันว่า "TinyFish แบบโอเพนซอร์ส" หมายถึงส่วนไหน: ใช้ API ที่โฮสต์ (Search และ Fetch ฟรี, Agent คิดตามการใช้งาน) หรือต้อง self-host ทั้งหมดด้วย SearXNG และ Crawl4AI
- [ ] นโยบายรันโค้ดอัตโนมัติ: เฉพาะโค้ดใน repo หรือให้ USER วางสคริปต์เอง (ต้องมี sandbox)
- [ ] คิวงาน: Redis Streams ตามแผนผัง หรือคิวใน PostgreSQL ตามสเปก v0.1 (เอกสารนี้ใช้ Redis Streams)
- [ ] สเปก v0.1 และภาพสี่โซนยังเขียน Dify กับ Human Review ต้องปรับให้ตรงแผนผังล่าสุด
- [ ] นโยบายส่งข้อมูลภายในไป LLM ภายนอก และผู้ถือกุญแจ API (Anthropic, Google, TinyFish)
- [ ] โดเมนข้อมูลทดสอบ: AI ภาครัฐ (ตามชุดส่งต่อ) หรือ cyber (ตัวอย่างในแผนผัง)
- [ ] มี GPU สำหรับ embedding และ OCR หรือไม่
- [ ] ใครดูแลโดเมนและพอร์ต 443 สำหรับให้ Claude Cowork เชื่อมเข้ามา
- [ ] ผู้ดูแล (Admin) ใน PoC ใช้ API key แบบง่าย หรือเชื่อม SSO

## 12. แหล่งอ้างอิง

หน้าที่เปิดอ่านจริง ณ 1 ธันวาคม 2569 (2026-12-01)

- [The TinyFish Cookbook (GitHub)](https://github.com/tinyfish-io/tinyfish-cookbook): endpoint Search และ Fetch ที่ใช้ฟรี, Agent และ Browser ที่คิดตามการใช้งาน, MCP server, SDK, CLI และสัญญาอนุญาต MIT ของตัวตัวอย่าง
- [Get started with custom connectors using remote MCP (Claude Help Center)](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp): ข้อกำหนดเครือข่าย (พอร์ต 443, เข้าถึงได้จากอินเทอร์เน็ตสาธารณะ), การยืนยันตัวตน และการใช้ใน Cowork
- [MCP specification: Authorization (2025-11-25)](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization): การยืนยันตัวตนเป็นทางเลือก, OAuth 2.1, protected resource metadata และ Bearer token ในทุกคำขอ

ชื่อเครื่องมือและโมเดลอื่น ๆ ในเอกสาร (SearXNG, Crawl4AI, Docling, PaddleOCR, Typhoon OCR, BGE-M3 และอื่น ๆ) มาจากความรู้ทั่วไป ไม่ได้ค้นเพิ่ม ควรตรวจสิทธิ์ใช้งานและเวอร์ชันก่อนล็อก
