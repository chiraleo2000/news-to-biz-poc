# คู่มือการใช้งาน — News-to-Biz · Microsoft Foundry Data Management Studio (v2)

> คู่มือสำหรับผู้บริหารและผู้ปฏิบัติงาน อธิบายการใช้งานระบบ **News-to-Biz** ตั้งแต่การเชื่อมแหล่งข้อมูล การดูแลคุณภาพ การค้นหาหลักฐาน การหาแนวโน้ม ไปจนถึงการนำเสนอโอกาสทางธุรกิจ
> ภาพประกอบทั้งหมดเป็นภาพหน้าจอจริงจาก Stack ที่รันอยู่ (`docs/manual/foundry-v2/`)

**สารบัญ**

1. [ภาพรวมระบบ (Data Management แบบครบ Loop 5 บทบาท)](#1-ภาพรวมระบบ-data-management-แบบครบ-loop-5-บทบาท)
2. [หน้าหลัก (Executive Overview & 5-Role Loop)](#2-หน้าหลัก-executive-overview--5-role-loop)
3. [คู่มือการใช้งานตามบทบาทและตัวอย่างสถานการณ์จริง](#3-คู่มือการใช้งานตามบทบาทและตัวอย่างสถานการณ์จริง-step-by-step-examples)
4. [ตัวอย่างการเรียกใช้งาน API จริง (`curl` & PowerShell)](#4-ตัวอย่างการเรียกใช้งาน-api-จริง-curl--powershell)
5. [การรันทดสอบและตรวจสอบระบบ](#5-การรันทดสอบและตรวจสอบระบบ)
6. [การเชื่อมต่อจากแอปส่วนที่ 3 ผ่าน Read-Only MCP (`n2b-mcp`)](#6-การเชื่อมต่อจากแอปส่วนที่-3-ผ่าน-read-only-mcp-n2b-mcp)
7. [จัดกลุ่มหัวข้อและหลังบ้าน](#7-จัดกลุ่มหัวข้อและหลังบ้าน)

---

## 1. ภาพรวมระบบ (Data Management แบบครบ Loop 5 บทบาท)

News-to-Biz เปลี่ยน "ข่าวและเอกสารที่กระจัดกระจาย" ให้เป็น "แนวโน้มและโอกาสทางธุรกิจที่ตรวจสอบย้อนกลับได้" โดยออกแบบแบบ **Automation-first** คือคนดูแลเฉพาะจุดตัดสินใจ ส่วนที่เหลือระบบทำเอง

```
Online (RSS / Catalog / Webhook / MCP / LINE)
        +                         ──►  Automated Pipeline  ──►  Knowledge Fusion
On-Premises (PDF / DOCX / HTML / MD / TXT / CSV / PNG / ZIP)
                                                    │
                          Trending Words + Business Opportunities
                                                    │
                  1-Click Raw Input Traceability (ย้อนดูข้อความดิบ / ลิงก์ต้นทาง / ไฟล์ต้นฉบับ)
```

**Pipeline 7 ขั้น**: รับเข้า → ตรวจคุณภาพ → คัดกรอง/แท็กคำสำคัญ → เชื่อมโยงความรู้ (Ontology/Graph) → สร้าง Signal → สร้างโอกาสทางธุรกิจ → นำเสนอผล

### 1.1 Loop 5 บทบาท (Role Matrix)

| # | บทบาท | หน้าที่หลักในระบบ | เมนูที่ใช้ | ผลลัพธ์ที่ส่งต่อ |
|---|-------|-------------------|-----------|------------------|
| 1 | **Data Admin** | นำข้อมูลเข้า: เชื่อมแหล่ง Online และอัปโหลดคลัง On-Premises | แหล่งข้อมูลและการเชื่อมต่อ | ข้อมูลดิบที่เข้าระบบอัตโนมัติ |
| 2 | **Data Steward** | ดูแลคุณภาพ: เจ้าของข้อมูล, มอบหมายแหล่ง/คลัง, ความสดใหม่ (SLA) | เจ้าของและคุณภาพข้อมูล | ข้อมูลที่มีเจ้าของและผ่านเกณฑ์คุณภาพ |
| 3 | **Data Analyst** | ค้นหาและตรวจสอบ: ข้อมูลดิบ ที่มา และความเชื่อมโยง Input → Output | ค้นหาข้อมูลและที่มา / ความเชื่อมโยงของข้อมูล | หลักฐานที่ตรวจสอบได้ |
| 4 | **Data Scientist** | หาแนวโน้ม: ปรับจูนคำสำคัญ คำพ้อง เกณฑ์คะแนน | คำสำคัญและความหมาย / คำที่กำลังมาแรง | ทะเบียนคำสำคัญที่ดีขึ้น |
| 5 | **Data Visualize / Executive** | นำเสนอผล: Trending Words และโอกาสทางธุรกิจ | โอกาสทางธุรกิจ / ติดตามและตรวจสอบย้อนหลัง | การตัดสินใจเชิงธุรกิจ |

### 1.2 บัญชีเข้าใช้งานและสิทธิ์ (RBAC)

ระบบมีบัญชีสาธิต 3 สิทธิ์ (เปิดด้วย `DEMO_AUTH_ENABLED=true`) — สลับมุมมองได้จากสวิตช์ **ADMIN / USER / VIEWER** บนแถบด้านบน

| Role | อีเมล | ผู้ใช้ตัวอย่าง | สิทธิ์ | บทบาทที่เหมาะ |
|------|-------|----------------|--------|----------------|
| `admin` | `admin@betimes.local` | สมชาย | จัดการทุกอย่าง: เชื่อมแหล่ง, สร้าง/ลบเจ้าของข้อมูล, อนุมัติ Source Request, ดู Audit | Data Admin, Data Steward |
| `user` | `user@betimes.local` | นิดา | อัปโหลด, มอบหมายข้อมูลให้เจ้าของ, ตั้งคำสำคัญ/คำพ้อง, ดู Signal/Graph | Data Steward, Data Analyst, Data Scientist |
| `viewer` | `viewer@betimes.local` | อาทิตย์ | อ่านอย่างเดียว: ภาพรวม, แนวโน้ม, โอกาส, ย้อนดูข้อมูลดิบ | Data Visualize / Executive |

> **รหัสผ่าน**: กำหนดในไฟล์ `.env` (`DEMO_ADMIN_PASSWORD`, `DEMO_USER_PASSWORD`, `DEMO_VIEWER_PASSWORD`) — ห้ามนำ `.env` เข้า Git
> ในหน้า Login กดปุ่มบัญชีสาธิตเพื่อเข้าได้ทันทีโดยไม่ต้องพิมพ์รหัสผ่าน (`POST /v1/auth/demo-login`)
> การย้อนดูข้อมูลดิบ (Raw Input) เปิดให้ **ทุกสิทธิ์** เพราะเป็นการอ่านอย่างเดียว

---

## 2. หน้าหลัก (Executive Overview & 5-Role Loop)

เมนูแรก **ภาพรวมวงจรข้อมูล** สรุปทั้ง Loop ในหน้าเดียว:

- **แถบวงจร 5 บทบาท** — แต่ละบทบาทแสดงตัวเลขของงานตัวเอง (เช่น แหล่งที่เชื่อมแล้ว, เจ้าของข้อมูล, รายการที่ตรวจได้, Candidate, โอกาสทางธุรกิจ) คลิกเพื่อกระโดดไปหน้าทำงานของบทบาทนั้น
- **เส้นทางข้อมูล Input → ระบบประมวลผลเอง → Output** — Input ฝั่ง Online (RSS/เว็บ, AI Agent, Webhook, ผู้ใช้ส่งเข้า) และ On-Premises (ไฟล์/คลังภายใน) ผ่าน Pipeline 7 ขั้น ออกมาเป็นโอกาสทางธุรกิจ, ความเชื่อมโยง, Signal
- **ตัวอย่างข้อมูลเข้าล่าสุด** — การ์ดข้อมูลดิบพร้อมป้าย Online/On-Prem ลิงก์ต้นทาง และปุ่ม **ดูข้อมูลดิบ**
- **คุณภาพและการกำกับดูแลข้อมูล**, **กลุ่มแหล่งข้อมูลที่ระบบเก็บให้อัตโนมัติ**, **ที่เก็บข้อมูล 4 แห่ง** (MinIO, PostgreSQL, Neo4j, Obsidian vault)

![ภาพรวมวงจรข้อมูลและ 5 บทบาท](manual/foundry-v2/01-overview-5roles.png)

*ภาพที่ 1 — หน้าภาพรวมสำหรับผู้บริหาร: วงจร 5 บทบาท + เส้นทาง Input → Output*

---

## 3. คู่มือการใช้งานตามบทบาทและตัวอย่างสถานการณ์จริง (Step-by-Step Examples)

### 3.1 Data Admin — นำข้อมูลเข้าแบบอัตโนมัติ

**เมนู:** `1 · นำข้อมูลเข้า` → **แหล่งข้อมูลและการเชื่อมต่อ**

**แหล่งข้อมูลที่รองรับ**

| กลุ่ม | ช่องทาง | วิธีเข้าระบบ |
|-------|---------|--------------|
| **Online** | RSS / เว็บข่าวออนไลน์ | Collector ดึงตามรอบอัตโนมัติ |
| | Catalog (ทะเบียนแหล่งข่าวสำเร็จรูป) | เลือกจาก Source Catalog แล้วเปิดใช้ |
| | Webhook | ระบบภายนอกยิงเข้า `POST /v1/...` ตาม Connection |
| | MCP (AI Agent) | เอเจนต์เรียก MCP Connector (ดู `docs/MCP_CONNECTOR.md`) |
| | LINE | ส่งลิงก์/ข้อความเข้า LINE Bot ให้ระบบรับเข้า |
| **On-Premises** | อัปโหลดหลายรูปแบบ | **PDF / DOCX / HTML / MD / TXT / CSV / PNG / ZIP** — เลือกคลัง 1 ใน 8 หมวดแล้วอัปโหลด |

**สถานการณ์ตัวอย่าง: ต้องการติดตามข่าวกฎหมายไซเบอร์เพิ่ม**

1. เข้า **แหล่งข้อมูลและการเชื่อมต่อ** ดูสถานะแหล่งเดิม (ป้ายอัตโนมัติ / วงจร Test → Approve → Activate)
2. เลือกแหล่งใหม่จาก Catalog หรือส่ง Source Request (ผู้ใช้ `user` ส่งตั๋วได้ — `admin` อนุมัติ)
3. กด **ทดสอบ** → **อนุมัติ** → **เปิดใช้งาน** แล้วปล่อยให้ Collector ทำงานตามรอบ ไม่ต้องป้อนข้อมูลเอง
4. ตรวจที่หน้า **ติดตามและตรวจสอบย้อนหลัง** ว่างานเข้าคิวและสำเร็จ

![แหล่งข้อมูลออนไลน์ที่ระบบเก็บให้อัตโนมัติ](manual/foundry-v2/08-sources-auto.png)

*ภาพที่ 2 — แหล่งข้อมูล Online ที่ดึงอัตโนมัติ*

**สถานการณ์ตัวอย่าง: นำเข้าเอกสารภายในองค์กร (On-Premises)**

1. เปิดแท็บอัปโหลด เลือก **คลังปลายทาง** (เช่น `presales` สำหรับ TOR/ข้อเสนอ)
2. ลากไฟล์ (PDF/DOCX/HTML/MD/TXT/CSV/PNG หรือ ZIP ที่รวมหลายไฟล์) ระบบแตกไฟล์ ตรวจชนิด และส่งเข้า Pipeline เอง (ไฟล์ซ้ำจะถูกข้ามด้วย idempotency)
3. ติดตามสถานะที่หน้างาน แล้วไปดูผลในคลัง On-Premises

![อัปโหลดแบบแยกทางเข้า Online/On-Prem](manual/foundry-v2/11-upload-split.png)

*ภาพที่ 3 — หน้าอัปโหลดแบบแยก (Split) หลายรูปแบบไฟล์*

---

### 3.2 Data Steward — เจ้าของข้อมูล (Data Owners)

**เมนู:** `2 · ดูแลคุณภาพ` → **เจ้าของและคุณภาพข้อมูล**

หน้านี้ตอบคำถาม "ข้อมูลชุดนี้ใครรับผิดชอบ และสดใหม่ตาม SLA หรือไม่"

- **การ์ดสรุป**: จำนวนเจ้าของข้อมูล, แหล่งที่ยังไม่มีเจ้าของ, ข้อมูลที่เกิน SLA, ข้อมูลรอตรวจ
- **ตารางเจ้าของข้อมูล**: ชื่อ/แผนก/ขอบเขต (`online` / `on_prem` / `hybrid`), หมวดและคลังที่ดูแล, SLA (ชั่วโมง), สถานะความสดใหม่ (ปกติ / ใกล้เกิน / เกิน SLA)
- ตัวอย่างเจ้าของที่มีมากับระบบ: `OWN-CYBER-01`, `OWN-AI-02`, `OWN-DELIVERY-03`, `OWN-PARTNER-04`

![หน้าเจ้าของและคุณภาพข้อมูล](manual/foundry-v2/02-data-owners-clean.png)

*ภาพที่ 4 — Data Owners: ทะเบียนเจ้าของและสถานะความสดใหม่*

**สถานการณ์ตัวอย่าง: มอบหมายแหล่งข่าวที่ยังไม่มีเจ้าของ**

1. ดูการ์ด "ยังไม่มีเจ้าของ" → คลิกเพื่อกรอง
2. เลือกเจ้าของ (เช่น `OWN-CYBER-01`) ในแถวของแหล่ง/ข้อมูล หรือใช้ปุ่มมอบหมายเป็นชุด (ผ่าน `POST /v1/data-owners/{id}/assign`)
3. เปิด **Owner Workbench** ของเจ้าของนั้นเพื่อดูแหล่งที่ดูแล, ความสดใหม่, และสั่ง **Sync** (ดึงแหล่งที่มอบหมายทันที) หรือ **Reprocess** (ประมวลผลระเบียนใหม่)
4. เจ้าของใหม่: ผู้ใช้ `admin` กด **เพิ่มเจ้าของข้อมูล** กรอกชื่อ อีเมล แผนก ขอบเขต หมวด/คลัง และ SLA

![Owner Workbench](manual/foundry-v2/09-owner-workbench.png)

*ภาพที่ 5 — Owner Workbench: พื้นที่ทำงานของเจ้าของข้อมูลแต่ละราย*

**คลังข้อมูลภายใน On-Premises 8 หมวด**

| คีย์คลัง | ความหมาย | ตัวอย่างเนื้อหา |
|----------|----------|------------------|
| `laws` | กฎหมาย | PDPA, พ.ร.บ.ไซเบอร์ |
| `standards` | มาตรฐาน | ISO 27001, NIST |
| `presales` | งานก่อนขาย | TOR, ข้อเสนอ, RFP |
| `postsales` | งานหลังขาย | รายงานส่งมอบ, MA |
| `partners` | พาร์ทเนอร์ | ข้อมูลคู่ค้า/Vendor |
| `capability` | ความสามารถของเรา | Credential, Solution profile |
| `agency` | หน่วยงาน | โปรไฟล์หน่วยงานรัฐ/เอกชน |
| `domain` | โดเมนที่โฟกัส | Playbook, องค์ความรู้โดเมน |

![คลังข้อมูลภายใน 8 หมวด](manual/foundry-v2/10-onprem-libraries.png)

*ภาพที่ 6 — คลัง On-Premises 8 หมวดพร้อมเจ้าของและจำนวนระเบียน*

---

### 3.3 Data Analyst — คลังข้อมูลดิบ ที่มา และการค้นหาหลักฐาน

**เมนู:** `3 · ค้นหาและตรวจสอบ` → **ค้นหาข้อมูลและที่มา** และ **ความเชื่อมโยงของข้อมูล**

#### (ก) คลังข้อมูลดิบและที่มา

ตารางแสดงข้อมูลขาเข้าทั้งหมด **Online + On-Premises** ในที่เดียว — คอลัมน์ *ข้อมูลต้นฉบับ (INPUT)*, *แหล่งที่มา*, *เจ้าของข้อมูล*, *สถานะ* (คัดกรองแล้ว / เชื่อมกราฟแล้ว / ...)

- กรอง: **ทั้งหมด / ข่าวและเว็บออนไลน์ / ไฟล์และคลังภายในองค์กร**, ตัวกรองเพิ่มเติม (ช่องทาง, ประเภท, หมวด, เจ้าของ, ขั้น Pipeline, ชนิดไฟล์)
- ค้นหาจากชื่อ เนื้อหา หรือลิงก์

![คลังข้อมูลดิบ Online + On-Prem](manual/foundry-v2/03-explore-raw-inputs.png)

*ภาพที่ 7 — ข้อมูลขาเข้าทั้งหมด พร้อมปุ่ม "ดูข้อมูลดิบและที่มา" ทุกแถว*

#### (ข) Raw Input & Traceability Drawer

กด **ดูข้อมูลดิบและที่มา** เพื่อเปิดลิ้นชักด้านข้าง ที่ช่วยให้ตรวจสอบ "ผลลัพธ์มาจากอะไร" ได้ในคลิกเดียว:

1. **ข้อความดิบเต็ม ๆ** — เนื้อหาต้นฉบับก่อนวิเคราะห์ (ตัดที่ 20,000 ตัวอักษรในมุมมองออนไลน์)
2. **ลิงก์ต้นทาง** — กดเปิดข่าว/เว็บจริงในแท็บใหม่ (Online)
3. **ดาวน์โหลดไฟล์ต้นฉบับ** — ไฟล์ที่อัปโหลดจริงจาก MinIO (On-Premises)
4. **Lineage** — ไล่ว่าระเบียนนี้ถูกแท็กเป็นคำใด เข้ากราฟโหนดไหน สร้าง Signal และโอกาสทางธุรกิจใดบ้าง

![Raw Input & Traceability Drawer](manual/foundry-v2/04-raw-input-drawer.png)

*ภาพที่ 8 — Drawer ดูข้อความดิบ ลิงก์ต้นทาง ดาวน์โหลดไฟล์ และสายเชื่อมโยง*

#### (ค) Knowledge Fusion — เชื่อมโยง Input → Output

เมนู **ความเชื่อมโยงของข้อมูล** รวม Online ⇄ On-Premises เข้าด้วยกัน: กราฟโหนด (ติดป้ายแหล่ง Online / On-Prem / Hybrid), เส้นข้ามขอบเขต และ **Fusion Path** ที่ไล่เป็นสาย `ข่าว Online → Signal → เส้นทางกราฟ → เอกสารภายใน On-Prem → โอกาสทางธุรกิจ`

**สถานการณ์ตัวอย่าง:** ข่าว "ร่างกฎหมายไซเบอร์ฉบับใหม่" (Online) ถูกเชื่อมกับเอกสาร TOR ของหน่วยงาน (On-Prem `presales`) ผ่านเอนทิตี "ความมั่นคงปลอดภัยไซเบอร์" → ระบบสร้างโอกาสทางธุรกิจ พร้อมสายหลักฐานทั้งสองฝั่ง ให้ Analyst กดไล่ตรวจได้ทุกจุด

![Knowledge Fusion Input → Output](manual/foundry-v2/05-fusion-input-output.png)

*ภาพที่ 9 — Fusion: กราฟข้าม Online/On-Prem และเส้นทางสู่โอกาสทางธุรกิจ*

#### (ง) ค้นหาหลักฐานแบบ Hybrid Search

แท็บ **คลังข้อมูลภายในองค์กร / Knowledge Search** ค้นข้อความด้วย **Hybrid Search** (คำค้นแบบข้อความ + ความหมายแบบเวกเตอร์) ข้ามคลัง 8 หมวด พร้อมคะแนนความเกี่ยวข้องและส่วนที่ตรงกับคำค้น เพื่อเลือกหลักฐานมาประกอบรายงาน

![Hybrid Knowledge Search](manual/foundry-v2/12-knowledge-search.png)

*ภาพที่ 10 — ค้นหาหลักฐานแบบ Hybrid จากคลังภายใน*

---

### 3.4 Data Scientist — ปรับจูนคำสำคัญ คำพ้อง และเกณฑ์คะแนน

**เมนู:** `2 · ดูแลคุณภาพ` → **คำสำคัญและความหมาย** และ `4 · หาแนวโน้ม` → **คำที่กำลังมาแรง**

งานของ Data Scientist คือทำให้ "ตัวกรองและตัวให้คะแนน" แม่นขึ้นเรื่อย ๆ:

1. **คำสำคัญ (Keyword Registry)** — เพิ่ม/ปรับน้ำหนัก (`weight`) ตามหมวด (news / law / ...)
2. **คำพ้อง (Synonyms)** — ระบบเสนอคำพ้อง ผู้ใช้กด **อนุมัติ/ปฏิเสธ** (`POST /v1/synonyms/{id}/decision`)
3. **เกณฑ์คะแนน** — ปรับเกณฑ์ตัดผ่าน (Threshold) เพื่อควบคุมว่าข่าวใดเข้าสู่ Graph/Signal
4. **Emerging Candidates** — ในแท็บ Trending Words กลุ่ม **Emerging** คือคำใหม่ที่โตเร็วแต่ยังไม่อยู่ในทะเบียน → กดเสนอ/ดันเข้า **ทะเบียนคำสำคัญ** (`POST /v1/keywords/proposals` แล้วอนุมัติที่ `.../decision`) เพื่อให้รอบเก็บข้อมูลถัดไปจับคำนี้โดยตรง

**สถานการณ์ตัวอย่าง:** เห็นคำว่า `post-quantum` ขึ้นเป็น Emerging 3 สัปดาห์ติด → เปิดดูข่าวต้นทางยืนยันว่าเป็นเรื่องจริง → ดันเข้าทะเบียนในหมวด Technology พร้อมคำพ้อง `PQC` → รอบถัดไประบบจะคัดข่าวกลุ่มนี้และให้คะแนนอัตโนมัติ

---

### 3.5 Data Visualize / Executive — Trending Words และโอกาสทางธุรกิจ

**เมนู:** `5 · นำเสนอผล` → **โอกาสทางธุรกิจ**, **ติดตามและตรวจสอบย้อนหลัง** และแท็บ **คำที่กำลังมาแรง**

#### (ก) Trending Words (Technology / Market / Policy)

- จัดกลุ่มคำเป็น **Technology**, **Market**, **Policy** (และ **Emerging** สำหรับคำใหม่)
- เลือกช่วงเวลา (7 วัน / 30 วัน หรือทุกช่วงเวลา) — ค่า **Momentum** เทียบ 7 วันล่าสุดกับ 7 วันก่อนหน้า
- ทุกคำมี **ลิงก์ข่าวจริง** ให้คลิกอ่านต้นฉบับ และปุ่มย้อนดูข้อมูลดิบ

![Trending Words พร้อมลิงก์ข่าวจริง](manual/foundry-v2/06-trends-with-sources.png)

*ภาพที่ 11 — คำที่กำลังมาแรงแยก 3 กลุ่ม พร้อมแหล่งข่าวอ้างอิง*

#### (ข) โอกาสทางธุรกิจ

การ์ดโอกาสแต่ละใบแสดงเหตุผล คะแนน กลุ่มเป้าหมาย และ **ข้อมูลต้นทาง (Input)** — กดเพื่อเปิด Drawer ดูข่าว/เอกสารดิบที่ใช้สร้างโอกาสนั้น ทำให้ผู้บริหารตอบได้ทันทีว่า "ข้อเสนอนี้อิงหลักฐานอะไร"

**สถานการณ์ตัวอย่าง (ผู้บริหารประชุมทีมขาย):**
1. เปิด **โอกาสทางธุรกิจ** เรียงตามคะแนน
2. เลือกการ์ดที่น่าสนใจ → ดู "ข้อมูลต้นทาง" → กดไปยังข่าวจริงและเอกสารภายในที่เกี่ยวข้อง
3. ใช้ข้อมูลนี้ประกอบการตัดสินใจเสนอขายโดยอ้างอิงได้ครบ

![โอกาสทางธุรกิจพร้อมข้อมูลต้นทาง](manual/foundry-v2/07-opportunities-with-input.png)

*ภาพที่ 12 — โอกาสทางธุรกิจที่ย้อนไปตรวจข้อมูลดิบได้ทุกการ์ด*

---

### 3.x การเข้าใช้งานผ่าน HTTPS

ค่าเริ่มต้นของ Stack เป็น HTTP (`http://127.0.0.1:3000`, เครื่อง Live ใช้ `13000`) หากต้องการเปิดผ่าน HTTPS สำหรับ PoC Mockup ให้เปิดบริการ `caddy` (reverse proxy + TLS จาก CA ภายในเครื่อง) ด้วย compose profile `https` — ไม่กระทบบริการอื่นและ HTTP เดิมยังใช้ได้ตามปกติ

```powershell
# เริ่ม (ต้องให้ console พร้อมใช้งานก่อน)
docker compose --profile https up -d --no-deps caddy
# หรือเปิดทั้ง Stack พร้อม HTTPS
docker compose --profile https up -d
```

- เปิดเบราว์เซอร์ที่ **`https://localhost:18443`** (หรือ `https://127.0.0.1:18443`) — พอร์ตกำหนดได้ด้วย `N2B_HTTPS_PORT` ใน `.env` (ค่าเริ่มต้น `18443`; ถ้าพอร์ตชนให้เปลี่ยนเป็นค่าอื่นแล้วรันคำสั่งเริ่มซ้ำ)
- การเรียก API ผ่าน HTTPS ใช้ path เดียวกัน เช่น `https://localhost:18443/api/health` (ผ่าน proxy ของ Console จึงไม่ต้องตั้งค่า CORS เพิ่ม)
- **ตั้งค่าความเชื่อถือ (ทำครั้งเดียว):** ใบรับรองออกโดย CA ภายในเครื่องของ Caddy (self-signed) หากยังไม่เชื่อถือ เบราว์เซอร์จะแจ้งเตือน "Your connection is not private" ให้รันสคริปต์ด้านล่างเพื่อนำเข้า Root CA เข้า Trusted Root ของ **ผู้ใช้ปัจจุบัน** (ไม่ต้องใช้สิทธิ์ผู้ดูแลระบบ; Windows จะถามยืนยัน 1 ครั้ง) แล้วรีสตาร์ตเบราว์เซอร์ (Firefox ต้องนำเข้าไฟล์ `.crt` เอง)

```powershell
.\scripts\https_trust_caddy_root.ps1
```

- หยุด / ลบบริการ HTTPS (ไม่แตะบริการและข้อมูลอื่น):

```powershell
docker compose --profile https stop caddy      # หยุดชั่วคราว
docker compose --profile https rm -f caddy     # ลบ container (Root CA ยังอยู่ใน volume caddy_data)
```

> หมายเหตุ: โหมดนี้ใช้สำหรับเครื่องที่รัน PoC เองเท่านั้น (bind ที่ `127.0.0.1`) — ใบรับรองสาธารณะที่เบราว์เซอร์ทุกเครื่องเชื่อถือต้องมีโดเมนจริงและ ACME (เช่น Let's Encrypt) ซึ่งอยู่นอกขอบเขตของ PoC

---

## 4. ตัวอย่างการเรียกใช้งาน API จริง (`curl` & PowerShell)

ค่าเริ่มต้นของ Stack: API `http://127.0.0.1:8000`, Console `http://127.0.0.1:3000` — เอกสาร Swagger ที่ `http://127.0.0.1:8000/docs`
ทุก endpoint (ยกเว้น login/health) ต้องแนบ `Authorization: Bearer <token>`

> ตัวอย่างใช้รหัสผ่านจากตัวแปรสภาพแวดล้อม — **อย่าฝังรหัสผ่านจริงลงในสคริปต์หรือ Git**

### 4.1 Login / Demo Token

**curl (bash)**

```bash
API=http://127.0.0.1:8000

# (ก) Demo login ตามบทบาท: admin | user | viewer (ต้องเปิด DEMO_AUTH_ENABLED=true)
TOKEN=$(curl -s -X POST "$API/v1/auth/demo-login" \
  -H "Content-Type: application/json" \
  -d '{"role":"admin"}' | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# (ข) Login ด้วยอีเมล/รหัสผ่าน
curl -s -X POST "$API/v1/auth/login" \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"admin@betimes.local\",\"password\":\"$DEMO_ADMIN_PASSWORD\"}"

# ตรวจว่าใช้งานในนามใคร
curl -s "$API/v1/auth/me" -H "Authorization: Bearer $TOKEN"
```

**PowerShell**

```powershell
$Api = "http://127.0.0.1:8000"
$Login = Invoke-RestMethod -Method Post -Uri "$Api/v1/auth/demo-login" `
  -ContentType "application/json" -Body (@{ role = "admin" } | ConvertTo-Json)
$Headers = @{ Authorization = "Bearer $($Login.access_token)" }
Invoke-RestMethod "$Api/v1/auth/me" -Headers $Headers
```

### 4.2 เจ้าของข้อมูล: `GET /v1/data-owners` และ `POST /v1/data-owners/{id}/assign`

`target_type` รองรับ: `source`, `connection`, `raw_record`, `internal_record`, `bucket`

```bash
# รายชื่อเจ้าของข้อมูล พร้อมสถิติความสดใหม่
curl -s "$API/v1/data-owners" -H "Authorization: Bearer $TOKEN"

# มอบหมายแหล่งข้อมูลให้ OWN-CYBER-01 (ใช้ source_id จริงจาก GET /v1/sources)
curl -s -X POST "$API/v1/data-owners/OWN-CYBER-01/assign" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"target_type":"source","target_ids":["SRC-NEWS-03"]}'
# -> {"owner_id":"OWN-CYBER-01","target_type":"source","updated_count":1}
```

```powershell
Invoke-RestMethod "$Api/v1/data-owners" -Headers $Headers

$Body = @{ target_type = "source"; target_ids = @("SRC-NEWS-03") } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$Api/v1/data-owners/OWN-CYBER-01/assign" `
  -Headers $Headers -ContentType "application/json" -Body $Body
```

### 4.3 คลังข้อมูล: `/v1/data-assets` (รายการ, Raw, Lineage)

`{kind}` คือ `online` หรือ `on_prem` ส่วน `{id}` คือ `asset_id` จากรายการ

```bash
# รายการข้อมูลดิบฝั่ง Online (ตัวกรองอื่น: channel, type, bucket, owner_id, stage, q, file_format, limit, offset)
curl -s "$API/v1/data-assets?origin=online&limit=5" -H "Authorization: Bearer $TOKEN"

# เก็บ asset_id ตัวแรกไว้ใช้ต่อ
ID=$(curl -s "$API/v1/data-assets?origin=online&limit=1" -H "Authorization: Bearer $TOKEN" \
  | python -c "import sys,json; print(json.load(sys.stdin)['items'][0]['asset_id'])")

# ข้อความดิบ + ลิงก์ต้นทาง (JSON)
curl -s "$API/v1/data-assets/online/$ID/raw" -H "Authorization: Bearer $TOKEN"

# ดาวน์โหลดไฟล์/ต้นฉบับ (download=1)
curl -s -OJ "$API/v1/data-assets/online/$ID/raw?download=1" -H "Authorization: Bearer $TOKEN"

# Lineage: tag -> graph -> signal -> opportunity
curl -s "$API/v1/data-assets/online/$ID/lineage" -H "Authorization: Bearer $TOKEN"
```

```powershell
$Assets = Invoke-RestMethod "$Api/v1/data-assets?origin=online&limit=1" -Headers $Headers
$Id = $Assets.items[0].asset_id
Invoke-RestMethod "$Api/v1/data-assets/online/$Id/raw" -Headers $Headers
Invoke-WebRequest "$Api/v1/data-assets/online/$Id/raw?download=1" -Headers $Headers -OutFile ".\raw-download.bin"
Invoke-RestMethod "$Api/v1/data-assets/online/$Id/lineage" -Headers $Headers
```

### 4.4 Intelligence: `GET /v1/intelligence/trends` และ `/fusion`

```bash
# Trending Words 30 วัน (category: all|technology|market|policy|emerging, window_days=0 คือทั้งหมด)
curl -s "$API/v1/intelligence/trends?window_days=30&category=all&limit=30" -H "Authorization: Bearer $TOKEN"

# Knowledge Fusion (origin: all|online|on_prem|hybrid)
curl -s "$API/v1/intelligence/fusion?origin=hybrid&limit=80" -H "Authorization: Bearer $TOKEN"
```

```powershell
Invoke-RestMethod "$Api/v1/intelligence/trends?window_days=30" -Headers $Headers
Invoke-RestMethod "$Api/v1/intelligence/fusion?origin=hybrid" -Headers $Headers
```

### 4.5 เติมชุดข่าวลิงก์จริง: `POST /v1/demo/seed-showcase`

สร้างข่าว/เอกสารตัวอย่างที่มี **ลิงก์จริง** ครอบคลุม **11 ช่องทาง** (idempotent — เรียกซ้ำไม่เกิดข้อมูลซ้ำ) ใช้ได้กับสิทธิ์ `user` หรือ `admin`; แหล่งที่ไม่ได้ Active ใน Stack จะถูกข้าม (`skipped`) ไม่ทำให้ทั้งชุดล้ม

```bash
curl -s -X POST "$API/v1/demo/seed-showcase" -H "Authorization: Bearer $TOKEN"
# -> {"seeded":N,"duplicates":M,"skipped":K,"items":[...]}
```

```powershell
Invoke-RestMethod -Method Post -Uri "$Api/v1/demo/seed-showcase" -Headers $Headers
```

---

## 5. การรันทดสอบและตรวจสอบระบบ

### 5.1 เริ่ม Stack

```bash
cp .env.example .env        # แก้รหัสผ่านทั้งหมดก่อนใช้งานจริง (PowerShell: Copy-Item .env.example .env)
docker compose up -d --build
docker compose ps           # ทุกบริการต้องเป็น (healthy)
```

เปิด Console ที่ `http://127.0.0.1:3000` แล้วเข้าด้วยบัญชีสาธิต

### 5.2 รัน Backend pytest

```bash
# ชุดทดสอบ Backend ทั้งหมด (รวม seed, Data Management, Intelligence)
docker compose -f docker-compose.yml -f docker-compose.e2e.yml --profile test run --rm --build test-backend

# ทดสอบเฉพาะไฟล์
docker compose -f docker-compose.yml -f docker-compose.e2e.yml --profile test run --rm test-backend \
  pytest -v /tests/backend/test_data_management_and_intelligence.py /tests/backend/test_seed_data.py
```

### 5.3 รัน Playwright (UI End-to-End บน Stack จริง)

```bash
docker compose --profile test run --rm --build playwright-e2e
```

สเปกอยู่ใน `tests/e2e/` (`stage1.spec.ts`, `stage2_workflow.spec.ts`, `foundry_tour.spec.ts` ฯลฯ) — `foundry_tour.spec.ts` เดินทัวร์ทั้ง 5 บทบาทและบันทึกภาพหน้าจอตามที่ใช้ในคู่มือนี้ (กำหนดโฟลเดอร์ผลลัพธ์ด้วย `FOUNDRY_PREVIEW_DIR`)

### 5.4 สรุปผลการตรวจสอบที่ยืนยันแล้ว

| รายการ | ผล |
|--------|----|
| Backend pytest (ชุดหลัก) | **155 / 155 ผ่าน** |
| Playwright E2E บน Live Stack | **3 / 3 specs ผ่าน** |
| ภาพหน้าจอจริงในคู่มือนี้ | **12 ภาพ** (`docs/manual/foundry-v2/`) |

> หมายเหตุ: ไฟล์ผลทดสอบดิบ (`docs/test-evidence/*`) ถูก ignore ใน Git; ภาพหน้าจอที่เป็นมาตรฐานของคู่มือคือ `docs/manual/foundry-v2/`

---

## 6. การเชื่อมต่อจากแอปส่วนที่ 3 ผ่าน Read-Only MCP (`n2b-mcp`)

สำหรับการสร้างกุญแจอ่านอย่างเดียวใน Console, รายการเครื่องมือค้นหา (`rag_search`, `rag_context`, `evidence_get`, `record_search`, `graph_neighbors` ฯลฯ), URL เชื่อมต่อ และตัวอย่างโค้ดสำหรับ Claude Agent SDK / Web App ดูรายละเอียดทั้งหมดได้ที่ [คู่มือเชื่อมต่อ Part 2 Read-Only MCP (`docs/MCP_CONNECT.md`)](MCP_CONNECT.md)

---

## 7. จัดกลุ่มหัวข้อและหลังบ้าน

เพื่อไม่ให้หัวข้อที่ติดตาม ข่าวที่เพิ่มเอง หรือข้อมูลภายในองค์กรมากองรวมกันอยู่ในหมวด **อื่น ๆ** เพียงอย่างเดียว ระบบรองรับการแบ่งกลุ่มแยกตามการใช้งาน 2 ขอบเขต:

| ขอบเขต | ใช้จัดกลุ่มอะไร | กลุ่มเริ่มต้นที่ระบบเตรียมไว้ |
| --- | --- | --- |
| **คลังข่าว (`news`)** | ประเภทแหล่งข่าว, ข่าวในคลังข่าว, หัวข้อที่ติดตาม | `ไอทีและ AI`, `หน่วยงานรัฐ`, `กฎหมาย`, `ความปลอดภัย/ไซเบอร์`, `อื่น ๆ` |
| **หลังบ้าน (`backoffice`)** | พาร์ทเนอร์, หน่วยงานรัฐ, ประกาศ/สัญญา, ลูกค้า, มาตรฐาน | `พาร์ทเนอร์`, `หน่วยงานรัฐ`, `ประกาศ/สัญญา`, `ลูกค้า`, `มาตรฐาน`, `อื่น ๆ` |

### 7.1 กรองคลังข่าวและสร้างกลุ่มใหม่ทันทีขณะเพิ่มหัวข้อหรือข่าว

1. ในหน้า **คลังข่าว** สามารถกดปุ่มกลุ่มด้านบนช่องค้นหาเพื่อคัดดูข่าวเฉพาะกลุ่มที่ต้องการ หรือกด **จัดการกลุ่ม** เพื่อเปลี่ยนชื่อ/ลบกลุ่ม
2. ในหน้า **หัวข้อที่ติดตาม** หรือ **เพิ่มข่าวหรือเอกสาร** เลือกกลุ่มจากช่องเลือกได้เลย — หากยังไม่มีกลุ่มที่ต้องการ ให้กด **`+ สร้างกลุ่มใหม่`**, พิมพ์ชื่อกลุ่ม เลือกสีป้าย และกด **`Enter`** เพื่อสร้างและเลือกกลุ่มนั้นทันที (ระบบกันชื่อซ้ำให้อัตโนมัติ)
3. หากลบกลุ่มที่ยังมีรายการอยู่ ระบบจะขอยืนยันก่อนแล้วย้ายรายการเหล่านั้นไปที่กลุ่ม **`อื่น ๆ`** โดยข้อมูลไม่หาย (กลุ่มเริ่มต้น `อื่น ๆ` จะไม่สามารถลบได้)

| คลังข่าวแยกตามกลุ่มและป้ายกลุ่มบนการ์ดข่าว | เพิ่มหัวข้อพร้อมสร้างกลุ่มใหม่ทันที (`+ สร้างกลุ่มใหม่`) |
| --- | --- |
| ![คลังข่าวกรองตามกลุ่ม](screenshots/74-news-groups-filter.png) | ![เพิ่มหัวข้อพร้อมสร้างกลุ่มใหม่ทันที](screenshots/75-topics-inline-group.png) |

### 7.2 จัดกลุ่มคลังข่าวหลายประเภทและข้อมูลหลังบ้าน (สำหรับผู้ดูแลระบบ)

- **แหล่งข่าวและการนำเข้า**: ผู้ดูแลระบบกำหนดกลุ่มให้แหล่งข่าวแต่ละประเภทได้โดยตรง (เช่น `ข่าวเทคโนโลยีและ AI` → `ไอทีและ AI`, `กฎหมายเทคโนโลยี` → `กฎหมาย`) และกด **จัดการกลุ่มคลังข่าว** เพื่อปรับชื่อหรือเพิ่มกลุ่มใหม่ได้ทันที
- **ข้อมูลหลังบ้าน** (เมนู **ข้อมูลหลังบ้าน** สำหรับ `admin`): รวบรวมข้อมูลภายในตามกลุ่ม (พาร์ทเนอร์, หน่วยงานรัฐ, ประกาศ/สัญญา, ลูกค้า, มาตรฐาน และกลุ่มที่สร้างเพิ่มเอง) มีช่องเพิ่มรายการแบบสั้นด้านซ้าย (ชื่อเรื่อง/หน่วยงาน, กลุ่ม + `+ สร้างกลุ่มใหม่`, รายละเอียดสั้น, ลิงก์อ้างอิง) และเปลี่ยนกลุ่มของแต่ละรายการได้ทันทีจากรายการด้านขวา

| แหล่งข่าวและการจัดกลุ่มคลังข่าวหลายประเภท | ข้อมูลหลังบ้านจัดกลุ่มพาร์ทเนอร์ หน่วยงานรัฐ และประกาศ |
| --- | --- |
| ![แหล่งข่าวและการจัดกลุ่มคลังข่าว](screenshots/76-admin-sources-groups.png) | ![ข้อมูลหลังบ้านจัดกลุ่มตามประเภท](screenshots/77-admin-backoffice-groups.png) |



### 7.3 สมัครใช้งาน การอนุมัติบัญชี และแหล่งจากลิงก์

- **สมัครใช้งาน (`#/register`)**: ผู้ใช้ใหม่กด **สมัครใช้งาน** จากหน้าเข้าสู่ระบบ กรอกชื่อที่แสดง อีเมล และรหัสผ่านอย่างน้อย 8 ตัวอักษร ระบบจะสร้างบัญชีเป็น **เจ้าของข้อมูล** ที่ยังเข้าใช้งานไม่ได้ และพาไปหน้ารอผู้ดูแลระบบอนุมัติ (`#/pending`) หากลองเข้าสู่ระบบก่อนได้รับอนุมัติ ระบบจะพากลับมาที่หน้ารออนุมัติเช่นกัน
- **อนุมัติและจัดการบัญชี (`ผู้ใช้ในระบบ`, สำหรับ `admin`)**:
  - รายการ **รออนุมัติ** แสดงผู้ที่สมัครเข้ามาใหม่ ผู้ดูแลเลือกบทบาทให้แต่ละคน (`เจ้าของข้อมูล`, `ผู้ตรวจข้อมูล`, `ผู้ชม`, `ผู้ดูแลระบบ`) แล้วกด **อนุมัติ** หรือ **ปฏิเสธ** (บัญชีที่ถูกปฏิเสธหรือปิดใช้งานจะเข้าสู่ระบบไม่ได้พร้อมข้อความแจ้งชัดเจน)
  - รายการ **ทุกบัญชี** ใช้เปลี่ยนบทบาทหรือ **ปิดใช้งาน / เปิดใช้งาน** บัญชีอื่นได้ทันที (ระบบป้องกันไม่ให้ปิดใช้งานบัญชีตัวเอง) และกด **เพิ่มผู้ใช้ใหม่** เพื่อสร้างบัญชีที่เปิดใช้งานทันทีได้
- **แหล่งจากลิงก์ (`แหล่งจากลิงก์`, สำหรับ `user` และ `admin`)**: เจ้าของข้อมูลส่งคำขอติดตามเว็บใหม่ (ชื่อแหล่ง ลิงก์ และเหตุผล) คำขอจะแสดงสถานะ `รอผู้ดูแลเปิดใช้` โดยยังไม่ดึงข่าวอัตโนมัติจนกว่าผู้ดูแลจะกด **เปิดใช้** (หรือ **ไม่เปิดใช้**) และผู้ขอหรือผู้ดูแลสามารถกด **ลบ** คำขอออกได้

| สมัครใช้งานและหน้ารออนุมัติ (`#/register`, `#/pending`) | จัดการคำขอและสิทธิ์บัญชี (`ผู้ใช้ในระบบ`) |
| --- | --- |
| ![สมัครใช้งาน](screenshots/78-register.png) ![หน้ารออนุมัติ](screenshots/79-pending.png) | ![ผู้ใช้ในระบบและคำขอรออนุมัติ](screenshots/80-admin-users-approval.png) |

**การส่งคำขอแหล่งจากลิงก์และการพิจารณาเปิดใช้ (`แหล่งจากลิงก์`)**

![แหล่งจากลิงก์และการอนุมัติโดยผู้ดูแล](screenshots/81-url-sources.png)

