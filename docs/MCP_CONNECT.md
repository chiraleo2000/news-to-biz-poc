# คู่มือเชื่อมต่อ Part 2 Read-Only MCP Gateway (`n2b-mcp`) สำหรับแอปส่วนที่ 3

> เอกสารนี้อธิบายการเชื่อมต่อบริการ **Read-Only MCP Gateway (ส่วนที่ 2.6)** ผ่าน Streamable HTTP (`/mcp`) เพื่อให้แอปพลิเคชันส่วนที่ 3 (เช่น Claude Agent SDK หรือ Web App) ค้นหาข่าว เอกสารดิบ ทะเบียนข้อมูล และกราฟความรู้ได้อย่างปลอดภัยโดยไม่สามารถแก้ไขข้อมูลได้

---

## 1. ภาพรวมบริการ `n2b-mcp` (Part 2.6)

ระบบแยก MCP ออกเป็น 2 บริการตามผังสถาปัตยกรรม (`diagrams/news-to-biz-Dataflow-architecture-Full-p2-6-mcp.png` และ `diagrams/news-to-biz-Dataflow-architecture-poc-structure-poc-end-to-end.png`):

| บริการ | หน้าที่ | พอร์ต | Path | สถานะ |
| --- | --- | --- | --- | --- |
| `mcp-ingest` (Part 1) | รับข้อมูลเข้าจาก Agent ภายนอก | `127.0.0.1:8101` | `/mcp` | Write / Ingest |
| `n2b-mcp` (Part 2.6) | **เกตเวย์อ่านอย่างเดียว** ให้ Part 3 ค้นข้อมูล | `127.0.0.1:8102` (ผ่าน Console `/mcp`) | `/mcp` | **Read-Only** |

ท่อประมวลผลทุกคำขอของ `n2b-mcp`:
1. **ตรวจสอบตัวตน (Auth)** — ตรวจ `Authorization: Bearer <key>` กับแฮช SHA-256 ในตาราง `ops.mcp_key` (ปฏิเสธทันทีด้วย HTTP `401` หากไม่มีคีย์ คีย์ผิด หมดอายุ หรือถูกยกเลิก)
2. **ตรวจสิทธิ์ (Scope)** — ตรวจสิทธิ์เฉพาะของแต่ละเครื่องมือ (`rag:read`, `raw:read`, `records:read`, `graph:read`) หากสิทธิ์ไม่พอจะได้ `scope_denied`
3. **จำกัดความถี่และแคช (Rate Limit + Cache)** — นับโควตาต่อคีย์ต่อนาทีใน Redis (`rl:{key_id}:{minute}`, ค่าเริ่มต้น `60 ครั้ง/นาที`)
4. **สืบค้นแบบอ่านอย่างเดียว (Read-Only Execution)** — รัน SQL ภายใต้ `SET TRANSACTION READ ONLY` และ role `n2b_reader` บน view `mcp.*` เท่านั้น และใช้เทมเพลต Cypher คงที่สำหรับ Neo4j (ไม่อนุญาต free SQL หรือ free Cypher)
5. **จัดรูปแบบผลลัพธ์ (Shape & Guardrails)** — ปกปิดข้อมูลส่วนบุคคล (อีเมล เบอร์โทร เลขบัตรประชาชน), แนบ `evidence_ids` และ `as_of`, และตัดผลลัพธ์ไม่ให้เกิน **100 KB** (`truncated: true`)
6. **บันทึกประวัติการใช้งาน (Audit)** — บันทึกทุกคำขอ (รวมถึงคำขอที่ถูกปฏิเสธ) ลง `ops.audit_event` พร้อม `key_id`, `tool`, `args_hash`, `rows`, `status`, `latency_ms`

---

## 2. ข้อมูลข่าวที่ค้นได้และการอัปเดตรายวัน

ระบบห้องข่าวนำเข้าข้อมูลจาก 4 โฟลเดอร์ข่าวล่าสุด (`ai-news`, `gov-news-thailand`, `police-news-intel-kit`, `tech-law-thailand`) และอัปเดตซ้ำอัตโนมัติทุก **24 ชั่วโมง** (`DESK_AUTO_IMPORT_HOURS=24`) พร้อมสร้างดัชนีค้นหา (`desk_items.tokens`) เพื่อให้ `n2b-mcp` ค้นข่าวล่าสุดได้ทันที

| หน้าแรกแสดงข่าวเด่นและยอดครบทุกแหล่ง | คลังข่าวรวมทุกแหล่งพร้อมตัวกรอง |
| --- | --- |
| ![หน้าแรกแสดงข่าวจากทุกแหล่ง](screenshots/70-user-home-4-sources.png) | ![คลังข่าวทั้งหมด](screenshots/71-news-all-sources.png) |

ผู้ดูแลระบบตรวจสอบตารางอัปเดตอัตโนมัติ ("รอบอัตโนมัติถัดไป") และสั่งนำเข้าทันทีได้ที่เมนู **แหล่งข่าวและการนำเข้า**:

![แหล่งข่าวและการนำเข้าอัตโนมัติราย 24 ชั่วโมง](screenshots/72-admin-sources-daily.png)

---

## 3. การสร้างและจัดการกุญแจใน Console (สำหรับ ADMIN)

1. เข้าสู่ระบบด้วยสิทธิ์ **ผู้ดูแลระบบ (`admin`)** แล้วเปิดเมนูซ้าย **กุญแจเชื่อมต่อระบบ**
2. กรอก **ชื่อกุญแจ**, เลือก **อายุการใช้งาน** (30 / 90 / 365 วัน หรือไม่กำหนด), และเลือก **สิทธิ์ที่อนุญาต (Scopes)**
3. กด **สร้างกุญแจใหม่** — ระบบจะแสดงรหัส `n2b_ro_...` **เพียงครั้งเดียว** (ฐานข้อมูลเก็บเฉพาะค่าแฮช SHA-256 ไม่เก็บรหัสจริง)
4. ในหน้ารายการกุญแจ สามารถดูคำนำหน้า (`key_prefix`), จำนวนครั้งที่เรียกใช้ (`call_count`), เวลาใช้งานล่าสุด (`last_used_at`), และกด **ยกเลิกกุญแจ** ได้ทันทีเมื่อต้องการปิดสิทธิ์
5. ด้านล่างของหน้าแสดง **ประวัติการเรียกดูข้อมูลล่าสุด** จาก `ops.audit_event`

![หน้าจัดการกุญแจเชื่อมต่อระบบสำหรับผู้ดูแล](screenshots/73-admin-mcp-keys.png)

### สิทธิ์ของกุญแจ (Scopes)

| Scope | ชื่อในหน้าจอ | เครื่องมือที่ใช้ได้ |
| --- | --- | --- |
| `rag:read` | ค้นหาข่าวและหลักฐาน | `rag_search`, `rag_context` |
| `raw:read` | อ่านเอกสารและข่าวต้นฉบับ | `evidence_get`, `raw_list`, `raw_get` |
| `records:read` | ค้นหาทะเบียนข้อมูลภายใน | `record_search`, `record_get`, `entity_lookup` |
| `graph:read` | ดูความสัมพันธ์ในกราฟ | `graph_neighbors`, `graph_paths` |
| *(ทุกสิทธิ์ที่ยังไม่ถูกยกเลิก)* | อ่านสถานะแค็ตตาล็อก | `list_sources`, `ingest_status` |

---

## 4. ที่อยู่สำหรับเชื่อมต่อ (Connection URLs)

| สภาพแวดล้อม | URL (`Streamable HTTP`) | หมายเหตุ |
| --- | --- | --- |
| Local HTTP (ผ่าน Console Nginx) | `http://127.0.0.1:13000/mcp` | แนะนำสำหรับทดสอบบนเครื่อง |
| Local HTTPS (ผ่าน Caddy TLS) | `https://localhost:18443/mcp` | เข้ารหัส TLS ภายในเครื่อง (`--profile https`) |
| **Public PoC HTTPS (ngrok)** | `https://ai-pc-dev-poc.ngrok-free.app/mcp` | สำหรับแอปส่วนที่ 3 / Claude Agent SDK ภายนอก |
| Direct MCP Port (ภายในเครื่อง) | `http://127.0.0.1:8102/mcp` | เชื่อมตรงโดยไม่ผ่าน Proxy |

> **หมายเหตุความปลอดภัย:** แม้ Public PoC URL จะเปิดผ่านอินเทอร์เน็ตโดยไม่มีรหัสผ่านระดับเว็บ แต่เส้นทาง `/mcp` **บังคับตรวจ `Authorization: Bearer <key>` ทุกคำขอ** (ไม่มีคีย์จะตอบ `401 Unauthorized` ทันที) และไม่มีเครื่องมือเขียนข้อมูลใด ๆ

---

## 5. รายการเครื่องมือที่เปิดใช้งาน (Tools Catalog)

| เครื่องมือ | Scope | พารามิเตอร์หลัก | ผลลัพธ์และแหล่งข้อมูล |
| --- | --- | --- | --- |
| `rag_search` | `rag:read` | `q`, `filters?`, `k=8`, `rerank=true`, `as_of?` | ค้นแบบผสม (FTS + Vector/RRF) ข้ามข่าวในห้องข่าวและ `chunks` พร้อม `evidence_ids`, `as_of`, `truncated` |
| `rag_context` | `rag:read` | `q`, `filters?`, `token_budget=6000`, `as_of?` | รวมเนื้อหาพร้อม citation tag ภายในงบ token |
| `evidence_get` | `raw:read` | `evidence_id` | ดึงข้อความอ้างอิง ตำแหน่ง และต้นทางจากรหัส `EV-...` หรือ `EV-DESK-...` |
| `raw_list` | `raw:read` | `type?`, `from_date?`, `to_date?`, `source?`, `cursor?`, `limit=20` | แสดงรายการข่าว/เอกสารดิบแบบแบ่งหน้าด้วย cursor |
| `raw_get` | `raw:read` | `doc_id` | อ่านเนื้อหาเต็มของข่าว (`N-...`) หรือเอกสารดิบ (`RAW-...`) |
| `record_search` | `records:read` | `db?`, `filters?`, `q?`, `cursor?`, `limit=20` | ค้นทะเบียนข้อมูลภายใน (กฎหมาย, หน่วยงาน, คู่ค้า ฯลฯ) พร้อมปกปิด PII |
| `record_get` | `records:read` | `record_id`, `version?` | อ่านรายการข้อมูลภายใน 1 รายการพร้อม `evidence_ids` |
| `entity_lookup` | `records:read` | `name`, `entity_type?`, `limit=5` | เทียบชื่อหน่วยงาน คู่ค้า กฎหมาย หรือความสามารถในระบบ |
| `graph_neighbors` | `graph:read` | `id`, `depth=1 (<=3)`, `rel_types?`, `direction="both"` | สำรวจโหนดและเส้นความสัมพันธ์ใน Neo4j ด้วยเทมเพลตที่กำหนดไว้ |
| `graph_paths` | `graph:read` | `from_id`, `to_id`, `max_hops=3 (<=4)`, `rel_types?` | หาเส้นทางเชื่อมโยงระหว่างสองเอนทิตีใน Neo4j |
| `list_sources` | ใด ๆ | *(ไม่มี)* | แสดงแหล่งข่าวทั้งหมด จำนวนรายการ และเวลาอัปเดตล่าสุด |
| `ingest_status` | ใด ๆ | `run_id?`, `limit=20` | ดูประวัติการนำเข้าข่าวและสถานะงานใน Pipeline |

---

## 6. ตัวอย่างการเชื่อมต่อจากแอปส่วนที่ 3

### 6.1 ทดสอบด้วยสคริปต์ตัวอย่าง (`scripts/mcp_client_example.py`)

```powershell
$env:N2B_MCP_KEY = "<วางรหัสกุญแจที่ได้จาก Console>"
$env:N2B_MCP_URL = "https://ai-pc-dev-poc.ngrok-free.app/mcp"
python scripts/mcp_client_example.py --query "PDPA"
```

### 6.2 ทดสอบด้วย `curl.exe` (Windows PowerShell)

```powershell
# เรียกโดยไม่ใส่กุญแจ -> ต้องได้ 401
curl.exe -s -o NUL -w "%{http_code}`n" https://ai-pc-dev-poc.ngrok-free.app/mcp

# เรียก tools/call ค้นคำว่า PDPA
curl.exe -s -X POST "https://ai-pc-dev-poc.ngrok-free.app/mcp" `
  -H "Authorization: Bearer $env:N2B_MCP_KEY" `
  -H "Content-Type: application/json" `
  -H "Accept: application/json, text/event-stream" `
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"rag_search","arguments":{"q":"PDPA","k":5}}}'
```

### 6.3 เชื่อมจาก Claude Agent SDK (Python)

```python
import os
from claude_agent_sdk import ClaudeAgentOptions

options = ClaudeAgentOptions(
    mcp_servers={
        "n2b": {
            "type": "http",
            "url": "https://ai-pc-dev-poc.ngrok-free.app/mcp",
            "headers": {"Authorization": f"Bearer {os.environ['N2B_MCP_KEY']}"},
        }
    },
    allowed_tools=[
        "mcp__n2b__rag_search",
        "mcp__n2b__rag_context",
        "mcp__n2b__evidence_get",
        "mcp__n2b__record_search",
        "mcp__n2b__graph_neighbors",
    ],
)
```

### 6.4 เชื่อมจาก Web App ฝั่ง Backend (TypeScript / Fetch)

ส่ง `POST` แบบ JSON-RPC 2.0 ไปยัง `https://ai-pc-dev-poc.ngrok-free.app/mcp` พร้อม header `Authorization: Bearer <N2B_MCP_KEY>` และ `Accept: application/json, text/event-stream` (เก็บกุญแจไว้ใน env ฝั่งเซิร์ฟเวอร์เท่านั้น ห้ามฝังในโค้ดฝั่งเบราว์เซอร์)

---

## 7. ขอบเขตจำกัดและข้อกำหนดในระดับ PoC

- **ไม่รวมใน PoC**: OAuth 2.1 PKCE (ใช้ Bearer API key ใน `ops.mcp_key`), `note_get` / `note_search` / `note_backlinks` (Obsidian vault tools), `graph_community` (GDS community detection), และ `doc_versions` / `compare_versions` / `list_signals` (มีรายการพื้นฐานใน `raw_list` / `ingest_status` แล้ว)
- **ขีดจำกัดคำตอบ**: ผลลัพธ์ที่ใหญ่กว่า `100 KB` จะถูกย่ออัตโนมัติและตั้งค่า `"truncated": true`
- **อัตราเรียกใช้งาน**: ค่าเริ่มต้น `60 ครั้ง/นาที` ต่อคีย์ (ปรับผ่าน `MCP_RATE_LIMIT_PER_MIN`) เมื่อเกินจะได้ error `rate_limited` พร้อม `retry_after_sec`
