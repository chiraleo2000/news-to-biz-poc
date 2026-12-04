# News-to-Biz PoC (ส่วนที่ 1: นำเข้าและจัดระเบียบข้อมูล)

ระบบนี้ทำตามแผน `diagrams/News-to-Biz แผนพัฒนา PoC บน Docker.md` และแผนผัง `diagrams/news-to-biz-Dataflow-architecture_v16-polish-preview.png`

```
ช่องทางนำเข้า                      Gateway            Step 1-7                                     ปลายทาง 4 ฐาน
A อัปโหลดไฟล์            ┐                                                                         ┌ MinIO (raw / parsed / structured / internal)
B Collector (RSS/เว็บ)    ├─→ collected_payload ─→ 1 รับเข้า → 2 อ่านต้นฉบับ → 3 กำกับคำ → 4 กราฟ ─┼ PostgreSQL + pgvector (record / chunk / เวกเตอร์ / evidence)
C AI agent (REST / MCP)   │   + provenance          → 5 เทียบกฎหมาย → 6 สัญญาณ → 7 Ontology      ├ Neo4j (โหนด / เส้น)
D TinyFish / โอเพนซอร์ส   ┘   + กันซ้ำด้วย hash                                                      └ Obsidian vault (ไฟล์ .md)
```

> ส่วนที่ 3 (การค้นพบโอกาส, `data-api`) อยู่นอกเกณฑ์ตรวจรับของ PoC นี้ ดูสถานะจริงที่ [`docs/PLAN_COVERAGE.md`](docs/PLAN_COVERAGE.md) — สำหรับการเชื่อมต่อแอปส่วนที่ 3 เข้ามาค้นข้อมูลผ่าน Read-Only MCP Gateway (`n2b-mcp` / `/mcp`) ดู [`docs/MCP_CONNECT.md`](docs/MCP_CONNECT.md) และตัวอย่าง [`scripts/mcp_client_example.py`](scripts/mcp_client_example.py)

## ภาพผลลัพธ์

ภาพทั้งหมดเป็นภาพหน้าจอจริงจาก stack ที่รันบนเครื่อง (Docker + LM Studio โมเดล `google/gemma-4-e2b`) ถ่ายโดย Playwright (`tests/e2e/desk.spec.ts`) ไฟล์ต้นฉบับอยู่ใน `tests/e2e/screenshots/desk/` ถ่ายใหม่ได้ด้วยคำสั่งในหัวข้อ 5

### 1. ผู้ใช้งาน: อ่าน ค้น ติดดาว ตั้งหัวข้อที่ติดตาม เพิ่มข่าว

| หน้าแรก (ข่าวเด่นจากทุกแหล่ง) | ค้นข่าวในคลัง |
| --- | --- |
| ![หน้าแรกของผู้ใช้](docs/screenshots/01-user-home.png) | ![ค้นข่าว](docs/screenshots/03-user-search.png) |

| รายละเอียดข่าวพร้อมสรุปของ AI | เพิ่มข่าวหรือเอกสาร |
| --- | --- |
| ![รายละเอียดข่าว](docs/screenshots/04-user-news-detail.png) | ![เพิ่มข่าว](docs/screenshots/07-user-add.png) |

### 2. ผู้ตรวจข้อมูลและผลสรุปของ AI

| ตรวจข้อมูลที่ระบบขอให้ดู | ผลสรุปของ AI พร้อมให้คะแนน |
| --- | --- |
| ![ตรวจข้อมูล](docs/screenshots/61-clean-reviewer-review.png) | ![ผลสรุปของ AI](docs/screenshots/62-clean-reviewer-ai.png) |

### 3. ผู้ดูแลระบบ: หน้าแรก แหล่งข่าวและประวัตินำเข้า

| หน้าแรก (เห็นยอดรอตรวจ) | แหล่งข่าวและการนำเข้า |
| --- | --- |
| ![หน้าแรกผู้ดูแล](docs/screenshots/12-admin-home.png) | ![แหล่งข่าว](docs/screenshots/10-admin-sources.png) |

### 4. ผู้ชม (ดูอย่างเดียว) และหน้าจอแท็บเล็ต

| ผู้ชม | แท็บเล็ต |
| --- | --- |
| ![ผู้ชม](docs/screenshots/30-viewer-home.png) | ![แท็บเล็ต](docs/screenshots/40-tablet-news.png) |

### 5. ระบบนำเข้าตามแผน PoC (เมนูของผู้ดูแลระบบ)

หน้าเหล่านี้คือ Console ตามแผนหัวข้อ 5.0 และ 2: ช่องทาง A–D → Step 1–7 → ปลายทาง 4 ฐาน

**ภาพรวมระบบนำเข้า 4 ช่องทาง** (Input → ประมวลผล Step 1–7 → Output และผลตรวจ 4 ฐานว่าตรงกัน)

![ภาพรวมระบบนำเข้า](docs/screenshots/50-admin-pipeline-overview.png)

| คู่มือเชื่อมข้อมูล A–D (คำสั่งคัดลอกได้) | การเชื่อมต่อและแหล่งข้อมูล |
| --- | --- |
| ![คู่มือเชื่อมข้อมูล](docs/screenshots/51-admin-connect-guide.png) | ![การเชื่อมต่อ](docs/screenshots/52-admin-connectors.png) |

**สถานะงาน** (ทุกงานจบด้วยสถานะ และงานที่ล้มบอกเหตุผล)

![สถานะงาน](docs/screenshots/53-admin-jobs.png)

## ประเมินเทียบแผนและ workflow

แผนอยู่ที่ `diagrams/News-to-Biz แผนพัฒนา PoC บน Docker.md` (ส่วนที่ 1 นำเข้าและประมวลผล, ส่วนที่ 2 ฐานข้อมูล, ส่วนที่ 3 ผู้ใช้ข้อมูลยังไม่ทำ)

**Workflow ที่ระบบทำจริง**

```mermaid
flowchart LR
  A[A อัปโหลดไฟล์] --> G
  B[B ตัวดึงอัตโนมัติ RSS/เว็บ] --> G
  C[C AI agent REST/MCP] --> G
  D[D TinyFish / webhook / โอเพนซอร์ส] --> G
  G[Gateway + provenance + กันซ้ำ] --> S[Step 1-7 รับเข้า อ่านต้นฉบับ กำกับคำ กราฟ เทียบกฎหมาย สัญญาณ Ontology]
  S --> ST[(MinIO / PostgreSQL+pgvector / Neo4j / Obsidian vault)]
  ST --> R[reconcile ตรวจ 4 ฐานตรงกัน]
  ST --> DESK[ห้องข่าว: นำเข้าข่าวเข้าคลัง]
  DESK --> V[ผู้ตรวจ: ยืนยัน แก้ ตัดออก]
  DESK --> AI[LM Studio สรุปข่าวและโอกาสธุรกิจ]
  AI --> RATE[ผู้ตรวจให้คะแนน ผู้ดูแลแก้คำสั่งแล้วเทียบ]
  DESK --> U[ผู้ใช้: ค้น ติดดาว ติดตามหัวข้อ]
```

**ตรงแผนหรือไม่** (ตามเกณฑ์ตรวจรับ 7 ข้อของแผนหัวข้อ 1 และ 2 ข้อที่เพิ่มใน `docs/PLAN_COVERAGE.md`)

| เกณฑ์ | ผล | หลักฐาน |
| --- | --- | --- |
| 1 ทุกบริการ healthy | ตรง | `docker compose ps` ทุกตัว healthy; ภาพ "ภาพรวมระบบนำเข้า" แสดง "ระบบพร้อมใช้งาน" |
| 2 ทั้ง 4 ช่องทางเข้าจนจบ | ตรง (D ทดสอบด้วย webhook จำลอง ไม่ได้ต่อ TinyFish จริง) | ภาพ "ภาพรวมระบบนำเข้า" แสดงจำนวนต่อช่องทาง |
| 3 ทุกงานจบด้วยสถานะ ล้มต้องบอกเหตุผล | ตรง | ภาพ "สถานะงาน" |
| 4 ข้อมูลถึงครบ 4 ฐาน | ตรง | ภาพ "ภาพรวมระบบนำเข้า" ผล reconcile "ตรงกันทั้ง 4 ฐาน" |
| 5 ย้อนรอยถึงต้นฉบับและข้อความอ้างอิง | ตรง ในระดับ API และ Record drawer เดิม | เทสต์ `test_ac5_*` (หน้า drawer ไม่ได้อยู่ในเมนูใหม่) |
| 6 ส่งซ้ำไม่สร้างซ้ำ | ตรง | เทสต์ `test_ac4_*`, `test_ac5_*`, `test_ac6_*` ผ่าน 9 จาก 9 เมื่อรันแยก (ในรอบรันเต็มเคยล้ม 1 ครั้ง เพราะเทียบข้อมูลตอนขั้นตอนเบื้องหลังยังไม่จบ ปรับเทสต์ให้รอจนนิ่งแล้ว) |
| 7 ช่องทางหนึ่งล้มไม่ลากช่องอื่น | ตรง | ภาพ "สถานะงาน" เห็นงานล้มพร้อมเหตุผล (ไฟล์ .exe ที่เทสต์ส่งเข้าไปโดยตั้งใจ) |
| 8 ข้อความสั่งการในเอกสารถูกเก็บเป็นข้อมูล | ตรง ตามเทสต์ `test_ac8_*` | ไม่มีหน้าจอ |
| 9 เอกสารฉบับใหม่แทนฉบับเก่า | ตรง ตามเทสต์ `test_ac9_*` | ไม่มีหน้าจอ |

**สิ่งที่เกินแผน** คือ "ห้องข่าว" (หน้าผู้ใช้ ผู้ตรวจ ผู้ดูแล ผู้ชม และผลสรุปของ AI) ซึ่งแผนไม่ได้กำหนด ถูกสร้างเป็นหน้าใช้งานหลัก ส่วน Console ตามแผนย้ายไปอยู่ในเมนูของผู้ดูแลระบบ (4 รายการท้ายเมนู: ระบบนำเข้า 4 ช่องทาง, คู่มือเชื่อมข้อมูล, การเชื่อมต่อและแหล่งข้อมูล, สถานะงาน) ก่อนหน้านี้เมนูเหล่านี้ถูกซ่อนไว้ ทำให้เกณฑ์ 1–4 ดูผ่านหน้าจอไม่ได้

**ยังไม่ได้ทำตามแผน:** ส่วนที่ 3 (`data-api` / `mcp-data`), เชื่อม TinyFish จริง, LINE webhook, SharePoint จริง, Vault, SSO ดูตารางเต็มที่ [`docs/PLAN_COVERAGE.md`](docs/PLAN_COVERAGE.md)

## สถานะการทดสอบ (ตามจริง ณ 4 ธ.ค. 2569)

ผลการทดสอบล่าสุดบนเครื่องจริง (`LLM_PROVIDER=bedrock`, `EMBED_PROVIDER=local`) หลังปรับระบบอนุมัติบัญชีผู้ใช้ การขอแหล่งจากลิงก์ จัดกลุ่มข่าว/หลังบ้าน, `n2b-mcp` Read-Only Gateway, และ `<dialog>` drawer (ไฟล์ผลลัพธ์ละเอียดเก็บไว้ใน `test-results/verify-20261204-2140/` นอก git):

| ชุดทดสอบ | ผล | หมายเหตุ |
| --- | --- | --- |
| Static checks (`compileall`, `ruff` ไฟล์ที่แก้, `npm run build`) | ผ่านทั้งหมด | 0 error ในไฟล์ที่แก้และรอบงานล่าสุด (ยังมี `ruff` ค้างเดิม 13 จุดในไฟล์เก่าที่ไม่ได้แก้) |
| Backend ชุดเป้าหมาย (อนุมัติบัญชี, ห้องข่าว unit/API, MCP, จัดกลุ่ม, auth, stage 2) | **66 ผ่านจาก 66** (109.28 วินาที) | `test_account_approval.py`, `test_news_desk_unit.py`, `test_news_desk_api.py`, `test_mcp_gateway.py`, `test_desk_groups.py`, `test_auth_hardening.py`, `test_stage2_workflow.py` |
| Playwright ห้องข่าว + อนุมัติบัญชี + Dialog + แหล่งจากลิงก์ (`tests/e2e/desk.spec.ts`) | **16 ผ่านจาก 16** (1.3 นาที) | ตรวจสิทธิ์ 4 บทบาท, อนุมัติ/ปฏิเสธ/ปิดใช้งานบัญชี, `<dialog>` focus/Escape/backdrop, คำขอแหล่งจากลิงก์, `problems.json = []` |
| MCP Read-Only E2E (`scripts/mcp_client_example.py` ผ่าน Local + ngrok `/mcp`) | **ผ่าน** | ไม่มีคีย์ `401` → สร้างคีย์ → `initialize` + `tools/list` (12 tools) → `rag_search("PDPA")` + ตรวจ `ops.audit_event` → ยกเลิกคีย์ `401` |
| Backend ชุดเต็ม (`docker compose --profile test run --rm test-backend`) — วัดก่อนแก้ b4/ac2b | **305 ผ่าน, 1 ล้ม, 1 ข้าม, 0 error** (14 นาที 38 วินาที) | Error เดิม 11 จุดใน `test_user_journey_api.py` และเทสต์อัปโหลด PNG ซ้ำ **ผ่านแล้วทั้งหมด** |
| `tests/backend/test_user_journey_api.py` ทั้งไฟล์ (รันซ้ำหลังแก้ b4 ไม่ได้รันชุดเต็มซ้ำ) | **27 ผ่านจาก 27** (6 นาที 54 วินาที) | `test_b4_step6_signals_and_domain_fit` ผ่าน 2 รอบติดกัน (2:16 และ 2:21 นาที) |
| `test_ac2b_collector_mock_rss_20_then_0_then_plus_1` (พร้อม overlay `docker-compose.e2e.yml`) | **1 ผ่านจาก 1** (43.7 วินาที) | 20 รายการ → 0 ใหม่ → +1 ตามแผน 11.1 ช่อง B |

รายละเอียดข้อที่ล้ม/ข้ามในชุด Backend เต็ม (ตอนวัด 305/1/1) และสถานะปัจจุบัน:

- **1 ข้าม (`test_ac2b_collector_mock_rss_20_then_0_then_plus_1`)**: ข้ามเมื่อไม่ได้เปิด overlay `docker-compose.e2e.yml` (`mock-rss`) — รันกับ overlay แล้วผ่าน (ดูตารางด้านบน) การรันชุดเต็มปกติโดยไม่ใช้ overlay จะยังแสดงเป็นข้าม
- **1 ล้ม (`test_b4_step6_signals_and_domain_fit`) — แก้แล้ว**: สาเหตุคือเทสต์ ไม่ใช่โค้ดผลิตภัณฑ์ เอกสารชุดทดสอบเดิมต่างกันแค่ tag จึงมี similarity 85–98% กับเอกสารจากการรันก่อนหน้าในฐานข้อมูลเดิม (`known=True` ถูกต้องตามนิยาม) ตอนนี้ `fixtures/generate_fresh_news.py` สร้างข่าว "ใหม่จริง" (คำสุ่มทุกรอบ, similarity ~20–29%) กับข่าวตามต่อที่ซ้ำมัน (~98%) แล้วเทสต์ตรวจเฉพาะสองฉบับนี้ว่า new และ known ตามลำดับ โดยไม่ลดเกณฑ์ 65%

ข้อจำกัดอื่นที่รู้อยู่:

- หน้า "ตรวจข้อมูล" มีงานค้างหลักร้อย (ระบบสุ่มตรวจ 1 ใน 10 ของข่าว 30 วันล่าสุดตอนนำเข้าข้อมูลย้อนหลัง) ผู้ตรวจต้องทยอยตรวจ
- รายการการเชื่อมต่อมีข้อมูลที่เทสต์ backend สร้างทิ้งไว้ (เช่น `mock rss`, `quota probe`) ควรลบก่อนส่งมอบจริง
- งานนำเข้าจาก PDF ที่มีไบต์ NUL เคยล้ม (`PostgreSQL text fields cannot contain NUL`) แก้แล้วใน `text_utils.thai_normalize` แต่งานเก่า 2 รายการที่ล้มยังอยู่ในหน้าสถานะงาน
- พอร์ตในตัวอย่างนี้เป็นค่าจาก `.env.example` (หน้าเว็บ 13000, API 18010) ถ้า `.env` ของคุณไม่ได้ตั้ง จะเป็น 3000 และ 8000

## ห้องข่าว (หน้าใช้งานหลักของ PoC)

เปิด http://127.0.0.1:13000 แล้วเลือกบทบาท หน้าจอแสดงเฉพาะเมนูของหน้าที่นั้น

| บทบาท | อีเมล | ใช้ทำอะไร |
| --- | --- | --- |
| ผู้ใช้งาน (นิดา) | user@betimes.local | อ่านและค้นข่าว ติดดาว ซ่อนข่าวที่ไม่เกี่ยว ตั้งหัวข้อที่ติดตาม เพิ่มข่าวหรือไฟล์ แจ้งข้อมูลผิด |
| ผู้ตรวจข้อมูล (ภูมิ) | reviewer@betimes.local | ตรวจ แก้ หรือตัดข่าวที่รอตรวจ ให้คะแนนผลสรุปของ AI |
| ผู้ดูแลระบบ (สมชาย) | admin@betimes.local | ทุกอย่างข้างบน + เปิดปิดแหล่งข่าว สั่งนำเข้า ดูประวัติและปัญหาการนำเข้า แก้คำสั่งที่ให้ AI และเทียบผล |
| ผู้บริหาร ดูอย่างเดียว (อาทิตย์) | viewer@betimes.local | ดูหน้าแรกและคลังข่าวอย่างเดียว |

รหัสผ่านอยู่ใน `.env` (`DEMO_*_PASSWORD`, ผู้ตรวจใช้ `DEMO_REVIEWER_PASSWORD` ค่าเริ่มต้น `ReviewerDemo!2026`) หรือกดปุ่ม "เข้าใช้งาน" ในหน้าเข้าสู่ระบบ

**ข่าวมาจากไหน:** โฟลเดอร์ข้างโปรเจกต์ `../ai-news`, `../gov-news-thailand`, `../police-news-intel-kit/github-pages/data` และ `../tech-law-thailand` (ต่อเข้า container แบบอ่านอย่างเดียว) ระบบนำเข้าเองตอนเปิดเครื่องและทุก `DESK_AUTO_IMPORT_HOURS` ชั่วโมง (ค่าเริ่มต้น 6) ผู้ดูแลสั่งนำเข้าทันทีได้ที่เมนู "แหล่งข่าวและการนำเข้า" การนำเข้าซ้ำไม่สร้างข่าวซ้ำ ข่าวที่เนื้อหาเปลี่ยนจะถูกส่งให้ผู้ตรวจดูอีกครั้ง

**ข่าวที่ต้องตรวจ:** กฎหมายใหม่ทุกฉบับ, ข่าวรัฐที่ไม่ทราบหน่วยงาน, ข่าวที่ต้นทางไม่มีหัวข้อ (ระบบตั้งหัวข้อให้), ข่าวที่เนื้อหาสั้นผิดปกติ, ข่าวที่ผู้ใช้เพิ่มหรือแจ้งว่าผิด และสุ่ม 1 ใน 10 ของข่าว 30 วันล่าสุด

**AI:** ใช้ LM Studio ตามหัวข้อ 1.1 ถ้ายังไม่เชื่อม ระบบใช้สรุปอย่างง่ายจากข้อมูลในคลังข่าวและบอกไว้ในหน้า "ผลสรุปของ AI" ทุกผลสรุปเก็บเวลา ผล และชุดคำสั่งที่ใช้ ผู้ตรวจให้คะแนน ผู้ดูแลแก้คำสั่งเป็นชุดใหม่แล้วเทียบคะแนนกับชุดเดิมได้ การสรุปเป็นชุดแสดงความคืบหน้าและกดหยุดได้ ระบบกรองคำตอบที่ AI ลอกคำถามกลับมา และแปลงรายการคำสำคัญที่ AI ส่งมาเป็นข้อความให้ถูกต้อง

**การเข้าใช้:** ทุกคำขอต้องมาจากการเข้าสู่ระบบ (โทเคน) หรือคีย์ของแหล่งข้อมูลเท่านั้น ระบบไม่เชื่อบทบาทที่เขียนมาในส่วนหัวคำขอแล้ว ถ้าจำเป็นต้องใช้แบบเดิมตอนพัฒนาบนเครื่องตัวเอง ตั้ง `ALLOW_HEADER_AUTH=true` ใน `.env` (ห้ามเปิดบนเครื่องที่คนอื่นเข้าถึงได้)

API ของหน้านี้อยู่ที่ `/v1/desk/*` (`services/api/app/routers/desk.py`), ตัวนำเข้าอยู่ที่ `services/shared/n2b_shared/news_desk.py`, ตารางอยู่ใน migration `006_news_desk.sql`–`008_demo_names_thai.sql`, หน้าจออยู่ที่ `console/src/desk/` หน้าเดิมแบบเทคนิค (`console/src/pages/*`) ไม่ได้อยู่ในเมนูแล้วแต่ยังเก็บไว้ในโค้ด

## 1. ติดตั้ง

ต้องมี Docker Desktop และ [LM Studio](https://lmstudio.ai) (โมเดลภาษารันบนเครื่องนี้ ไม่ต้องใช้คีย์ cloud)

```powershell
# คำสั่งเดียว: ตรวจ Docker + LM Studio, สร้าง .env (สุ่มรหัสผ่านให้), build, up -d --wait, แสดง URL และโมเดลที่ใช้อยู่
powershell -ExecutionPolicy Bypass -File scripts\local_up.ps1
```

หรือทำเอง:

```powershell
copy .env.example .env      # แก้รหัสผ่านใน .env ก่อนใช้งานจริง (change-me-...)
docker compose up -d --build        # เครื่องที่ plugin ใช้ไม่ได้ให้ใช้ docker-compose แทน
docker compose ps                   # ทุกบริการต้องเป็น (healthy)
```

| บริการ | URL (เครื่องตัวเอง) |
| --- | --- |
| หน้าเว็บ Console | http://127.0.0.1:13000 |
| API (Swagger) | http://127.0.0.1:18010/docs |
| MCP นำเข้าข้อมูล | http://127.0.0.1:8101/mcp |
| MinIO Console | http://127.0.0.1:19001 |
| Neo4j Browser | http://127.0.0.1:17474 |

พอร์ตแก้ได้ใน `.env` (`N2B_*_PORT`) ค่าเริ่มต้นเลี่ยงพอร์ตของโปรเจกต์อื่นบนเครื่อง

### 1.1 โมเดลในเครื่องด้วย LM Studio (ค่าเริ่มต้น)

`LLM_PROVIDER=lmstudio` และ `EMBED_PROVIDER=lmstudio` เป็นค่าเริ่มต้นของ `.env.example` / `docker-compose.yml` LLM ใช้ใน Step 3 (QA แท็ก, คัดคำสำคัญ), Step 4 (สกัดกราฟ + ตรวจ quote), entity resolution และ rerank ของ `search_evidence` ส่วน embedding ใช้กับ chunk / การค้นหาเวกเตอร์

**ตั้งค่า LM Studio**
1. ดาวน์โหลดโมเดลแชต ค่าแนะนำคือ `google/gemma-4-e2b` (Gemma 4 E2B ตัวเล็ก เร็วพอบนโน้ตบุ๊ก ตั้งไว้ใน `LMSTUDIO_MODEL`) และโมเดล embedding (แนะนำ `nomic-embed-text-v1.5` หรือ `embeddinggemma` / `bge-m3`)
2. แท็บ Developer → โหลดโมเดลทั้งสอง → ตั้ง Context Length อย่างน้อย **8192** (Step 4 ส่งเอกสารได้ถึง ~8,000 ตัวอักษร) → **Start Server** (พอร์ต 1234)
3. ไม่ต้องเปิด "Serve on Local Network" บน Docker Desktop ปกติ (container เรียกผ่าน `host.docker.internal`) เปิดเฉพาะเมื่อใช้ Linux/WSL ที่เข้าถึง localhost ของ host ไม่ได้
4. ตรวจ: `curl http://localhost:1234/v1/models` ต้องเห็นรายชื่อโมเดล

**ตัวแปรใน `.env`** (ปล่อยว่างได้ = ใช้โมเดลแรกที่โหลดอยู่ `local_up.ps1` จะ pin ให้)

| ตัวแปร | ความหมาย |
| --- | --- |
| `LMSTUDIO_BASE_URL` | `http://host.docker.internal:1234/v1` (จาก container) / `http://localhost:1234/v1` (รันนอก Docker) |
| `LMSTUDIO_MODEL`, `LMSTUDIO_FAST_MODEL` | id โมเดลแชต / โมเดลเบาสำหรับงานสั้น (ไม่ใส่ = ใช้ตัวหลัก) |
| `LMSTUDIO_EMBED_MODEL` | id โมเดล embedding |
| `LMSTUDIO_TIMEOUT` | วินาทีที่รอ 1 คำตอบ (ค่าเริ่มต้น 180) |
| `LMSTUDIO_API_KEY` | ข้อความอะไรก็ได้ (LM Studio ไม่ตรวจ) |
| `LMSTUDIO_EMBED_QUERY_PREFIX/DOC_PREFIX` | prefix ของ embedding (อัตโนมัติสำหรับ nomic / embeddinggemma) |

**สลับ provider:** แก้ `.env` แล้ว `docker compose up -d` — `LLM_PROVIDER=mock` (กฎอย่างเดียว ไม่เรียกโมเดล), `bedrock` (cloud, ต้องมีคีย์), `lmstudio`; `EMBED_PROVIDER=local|lmstudio|bedrock|tei`

**พฤติกรรมเมื่อ LM Studio ไม่พร้อม:** worker ไม่ล่ม LLM คืนค่าว่างแล้วใช้กฎ (catalog / คำสำคัญ) เหมือนโหมด mock; เชื่อมต่อไม่ได้จะพักเรียก 20 วินาทีเพื่อไม่ให้งานค้าง; embedding ถอยไปใช้ตัวฝังแบบ hash ในตัว (เวกเตอร์สองชนิดเทียบกันไม่ได้ จึงควรรันงานใหม่เมื่อ LM Studio กลับมา) โมเดล embedding ที่ได้ <1024 มิติจะเติมศูนย์ให้เท่าคอลัมน์ pgvector (cosine ไม่เปลี่ยน) ถ้าเกิน 1024 ระบบถอยไปใช้ hash

**ตรวจว่าใช้โมเดลอะไร / ติดต่อได้ไหม:** `GET http://127.0.0.1:18010/v1/system/llm` หรือ `powershell scripts\llm_status.ps1`

**แก้ปัญหา LM Studio**

| อาการ | แก้ |
| --- | --- |
| `/v1/system/llm` บอก `reachable: false` | ยังไม่ Start Server / พอร์ตไม่ใช่ 1234 / Windows Firewall บล็อก — อนุญาต LM Studio (Private network) แล้ว `docker exec <api> curl http://host.docker.internal:1234/v1/models` |
| `host.docker.internal` ไม่รู้จัก | ใช้ Docker Desktop หรือคงบรรทัด `extra_hosts: host.docker.internal:host-gateway` ใน compose (มีให้แล้ว) |
| `model not found` / HTTP 404 | `LMSTUDIO_MODEL` ไม่ตรง id ใน `/v1/models` — แก้หรือปล่อยว่าง |
| timeout / งานช้า | โมเดลโหลดครั้งแรกหรือรันบน CPU ช้า: ใช้โมเดลเล็กลง, เพิ่ม `LMSTUDIO_TIMEOUT`, คาดว่า 1 เอกสารใช้เวลาหลายสิบวินาที-นาที |
| log มี `Failed to load model ... canceled` / embedding ถอยไปใช้ hash | LM Studio สลับโมเดลเข้า-ออกหน่วยความจำ (JIT) ระหว่างแชตกับ embedding — โหลดทั้งสองโมเดลค้างไว้พร้อมกัน (ปิด Auto-unload / JIT) หรือใช้โมเดลที่เล็กลงให้พอดี RAM/VRAM |
| เทสต์ที่มี deadline ตายตัว (180–420 วินาที) หมดเวลา | เทสต์แนว end-to-end ออกแบบไว้กับโหมดกฎ: บนโมเดลโลคัลที่ช้า ให้รันด้วย `LLM_PROVIDER=mock EMBED_PROVIDER=local` (เช่น `$env:LLM_PROVIDER='mock'` ก่อน `docker-compose up -d`) |
| กราฟออกมาจาก catalog ไม่ใช่จาก LLM | โมเดลตอบ JSON ไม่ได้/quote ไม่ตรงต้นฉบับ (ถูกกันไว้ตั้งใจ) — ใช้โมเดลที่ใหญ่ขึ้น ดู log `docker compose logs worker-analyze` |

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

### 5.1 วิธีรันเทสต์ทีละชุด

ทุกคำสั่งรันที่โฟลเดอร์โปรเจกต์ และต้องขึ้น stack ก่อน (`docker compose up -d`) บริการเทสต์ `test-backend` และ `playwright-e2e` อยู่ใน profile `test` ของ `docker-compose.yml` โค้ดเทสต์อยู่ที่ `tests/backend/` และ `tests/e2e/`

```powershell
# Backend: เฉพาะห้องข่าว (unit + API)
docker compose --profile test run --rm test-backend pytest -q backend/test_news_desk_unit.py backend/test_news_desk_api.py

# Backend: ไฟล์เดียวหรือเลือกด้วย -k
docker compose --profile test run --rm test-backend pytest -q backend/test_stage1_integration.py
docker compose --profile test run --rm test-backend pytest -v backend/test_plan_acceptance.py -k "ac4 or ac5 or ac6"

# Playwright: เฉพาะห้องข่าว (ตั้งค่าใน tests/e2e/playwright.config.ts: เทสต์ละ 60 วินาที, expect 15 วินาที, workers 1)
docker compose --profile test run --rm --build playwright-e2e npx playwright test desk.spec.ts
```

หลังแก้โค้ดใน `services/` หรือ `console/` ต้อง build บริการที่เกี่ยวข้องใหม่ก่อนรัน เพราะ container รันโค้ดจาก image: `docker compose up -d --build api console worker-ingest worker-tag worker-analyze` (เทสต์ backend จะ build image ของตัวเองให้เมื่อใส่ `--build`)

ผลที่ผ่านมาเก็บไว้ที่ `test-results/<ชื่อรอบ>/` ได้ด้วยการ redirect เช่น `... *> test-results\my-run\backend.txt` ภาพหน้าจอของ Playwright ไปที่ `tests/e2e/screenshots/desk/` (ไฟล์ `problems.json` ในโฟลเดอร์เดียวกันต้องว่างเปล่า)

รอบเต็มและความครอบคลุม:

```powershell
# ชุดเต็มทั้งหมด (ใช้เวลานาน บนโมเดลในเครื่องราว 1 ชั่วโมง)
docker compose -f docker-compose.yml -f docker-compose.e2e.yml --profile test run --rm --build test-backend

# สคริปต์ความครอบคลุม (ผลที่ docs/test-evidence/coverage/)
powershell -ExecutionPolicy Bypass -File scripts\run_fresh_coverage.ps1
```

ระวัง: `scripts\run_fresh_coverage.ps1` ปิด stack พร้อมลบ volume (ฐานข้อมูลว่างเปล่าเพื่อเริ่มใหม่) อย่ารันบนเครื่องที่มีข้อมูลที่ต้องการเก็บ

ตรวจ LLM ที่ใช้อยู่: `powershell scripts\llm_status.ps1` หรือ `GET /v1/system/llm`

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
