# แผน → โค้ด → เทสต์ → UI (สถานะตามจริง)

อ้างอิงแผน: `diagrams/News-to-Biz แผนพัฒนา PoC บน Docker.md` และภาพ `diagrams/news-to-biz-poc-Dataflow-architecture_v16-polish-preview.png`

ผลรันล่าสุดอยู่ใน `docs/test-evidence/` (สร้างใหม่ทุกครั้งที่รัน `scripts/run_fresh_coverage.ps1`)

## เกณฑ์ตอบรับ (แผนข้อ 1)

| # | เกณฑ์ | โค้ด | เทสต์อัตโนมัติ | ที่เห็นใน UI |
|---|-------|------|----------------|--------------|
| 1 | ทุก service ขึ้นและ healthy | `routers/health.py`, healthcheck ใน `docker-compose.yml` | `test_ac1_every_service_is_healthy` | หน้าแรก: system-ready |
| 2 | ข้อมูลตัวอย่างเดินครบ Step 1–7 ทุกช่องทาง A/B/C/D | `ingest.py`, `collector/runner.py`, `mcp/ingest.py`, webhook `/v1/webhooks/tinyfish` | `test_ac2_channel_sample_travels_step_1_to_7[A,C,D]`, `test_ac2b_collector_mock_rss_20_then_0_then_plus_1` (B), `test_ac2d_*` (provider สลับได้, สัญญา webhook) | หน้า "เริ่มต้นเชื่อมข้อมูล" + JobTracker |
| 3 | ทุกงานจบด้วยสถานะ และความล้มเหลวบอกเหตุผล | `job_runs`, DLQ `n2b:dlq` | `test_ac3_*`, `test_ac7_*` | หน้าสถานะงาน |
| 4 | เอกสารอยู่ครบทั้ง 4 ฐาน และ reconcile ตรวจได้ | `n2b_shared/reconcile.py`, `/v1/pipeline/reconcile` | `test_ac4_document_exists_in_every_store`, `test_ac4_reconcile_*` (รวมกรณีลบ object แล้วต้องตรวจเจอ) | StoresPanel (หน้าแรก + หน้าเริ่มต้น) |
| 5 | ย้อนรอยจากข้อมูลถึงไฟล์ต้นฉบับและข้อความที่อ้าง | provenance, offset_map, evidence | `test_ac5_*` | Record drawer |
| 6 | ส่งซ้ำไม่สร้างของใหม่ (idempotent) | `idempotency_key`, content hash, `{source}:{url}` | `test_ac6_*`, `test_ac2_upload_duplicate_is_flagged_at_request_time` | ข้อความ "ซ้ำ" ใน JobTracker |
| 7 | ช่องทางที่พังไม่ลากช่องทางอื่น | ingest worker → DLQ | `test_ac7_a_failing_channel_is_isolated_and_explained` | หน้าสถานะงาน |
| 8 | ข้อความสั่งการในเอกสารถูกเก็บเป็นข้อมูล | prompt-injection ถูกเก็บเป็น text | `test_ac8_*`, `test_prompt_injection_text_is_stored_as_data_not_executed` | — |
| 9 | เอกสารฉบับใหม่แทนฉบับเก่า | `doc_version`, `supersedes_id` | `test_ac9_*` | — |

## UI ตามแผน

หน้าเหล่านี้อยู่ในเมนูของผู้ดูแลระบบ 4 รายการท้ายเมนู ("ระบบนำเข้า 4 ช่องทาง", "คู่มือเชื่อมข้อมูล", "การเชื่อมต่อและแหล่งข้อมูล", "สถานะงาน") ภาพหน้าจออยู่ใน README และ `tests/e2e/screenshots/desk/50-53-*.png` ทดสอบด้วย `tests/e2e/desk.spec.ts`

| ส่วน | ไฟล์ | เทสต์ |
|------|------|-------|
| ช่องทาง A–D → Step 1–7 → 4 ฐาน (หน้าแรก) | `console/src/pages/DashboardPage.tsx` | `journey.spec.ts`, `stage1.spec.ts` |
| คู่มือเชื่อมข้อมูล A–D พร้อมคำสั่งคัดลอก ปุ่มลองส่ง | `console/src/pages/GuidePage.tsx`, `CopyBlock.tsx`, `JobTracker.tsx` | `manual.spec.ts` |
| ผล reconcile 4 ฐาน | `console/src/components/StoresPanel.tsx` | `manual.spec.ts`, `journey.spec.ts` |
| ขั้นตอน connector / source / ticket | `ConnectorsPage.tsx` | `journey.spec.ts`, `stage2_workflow.spec.ts` |

## ยังไม่ได้ทำ หรือยังไม่ครอบคลุม (บอกตรง ๆ)

| รายการ | สถานะ | เหตุผล |
|--------|-------|--------|
| Part 3 `data-api` / `mcp-data` | ยังไม่ทำ | อยู่นอกขอบเขตรอบนี้ ใน UI ส่วน "โอกาสวันนี้" ติดป้ายว่า out-of-scope |
| เชื่อม TinyFish ของจริง | ไม่ได้ทดสอบ | ทดสอบเฉพาะสัญญา webhook (ส่งเองด้วยข้อมูลจำลอง) ไม่มี API key จริง |
| embed profile | ไม่ได้ทดสอบ | ใช้ embedding ค่าเริ่มต้นของ stack |
| หยุด worker กลางทางแล้วต้องไม่เสียข้อมูล | ทดสอบมือเท่านั้น | เทสต์อัตโนมัติยังไม่มี |
| SSRF ฝั่งลบ (private host ถูกบล็อก) | ยังไม่มีเทสต์ | มี `netguard` แต่ stack ทดสอบเปิด `FETCH_ALLOW_PRIVATE=true` เพื่อให้ mock RSS ใช้งานได้ |
| LINE webhook, SharePoint จริง, Vault, SSO | นอกขอบเขต PoC | ตามที่แผนระบุ |
| SonarQube scan เต็มโปรเจกต์ | ดูสรุปในแชต | ต้องใช้ image และ token ของ SonarQube ใน Docker |
