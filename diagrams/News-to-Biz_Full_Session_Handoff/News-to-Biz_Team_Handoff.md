# News-to-Biz | เอกสารส่งต่อทีมและโจทย์ทำ Mock

25 พฤศจิกายน 2569 · Betimes · ฉบับรวบรวมสาระและข้อสรุปจากการออกแบบ

## เริ่มอ่านตรงนี้

เป้าหมายคือทำให้ทีมเห็น **โอกาสที่ยังไม่ได้ตั้งคำถาม** โดยนำข่าว เทรนด์ Agenda นโยบาย งบ และการเปลี่ยนแปลงด้านเทคโนโลยี มาเชื่อมกับ Domain หน่วยงาน ภารกิจ กฎหมาย Presales, Postsales และความสามารถของ Betimes ระบบมีทั้ง **Unknown Discovery** ที่เริ่มเองจากข้อมูลใหม่หรือรอบสำรวจ และ **Known Search** ที่เริ่มจากโจทย์คน

Mock ต้องเล่าให้เห็นว่า **อะไรเปลี่ยน → พบแบบแผนอะไร → เชื่อมผ่านอะไร → กระทบใคร → เป็นโอกาสอะไร** ผลลัพธ์เป็นสมมติฐานพร้อมหลักฐานลงวันที่และข้ออนุมาน การคุยยืนยันกับลูกค้าและวงจรเรียนรู้อยู่ใน Framework ระยะถัดไป

## 1. กรอบธุรกิจ

| ส่วน | หน้าที่ |
|---|---|
| ซ้าย | รวบรวมข่าว เทรนด์ Agenda นโยบาย กฎหมาย งบ และเทคโนโลยี |
| ขวา | ใช้ฐานที่ Betimes โฟกัส รวมความรู้หน่วยงาน โครงสร้าง ภารกิจ กระบวนงาน/SOP ระบบ งบ Pain Point งาน Presales / Postsales ความสามารถ และพาร์ตเนอร์ |
| กลาง | ตรวจความเปลี่ยนแปลง หาแบบแผนซ้ำ สร้างความเชื่อมโยงข้ามชุดข้อมูล ไล่ผลกระทบ และสังเคราะห์โอกาส |
| ปลายทาง | ต่อโครงการเดิม เสนอโครงการใหม่ สร้างบริการขายซ้ำ หรือสำรวจธุรกิจใหม่ |

**Signal** คือหลักฐานที่ทำให้การประเมินโอกาสเปลี่ยน เช่น มีการแต่งตั้งผู้รับผิดชอบ กำหนดวันเริ่มหรือเส้นตาย ตั้งงบนำร่อง พบโจทย์เดียวกันในหลายหน่วยงาน หรือแผนเลื่อนจนจังหวะเดิมเปลี่ยนไป ข่าวหลายชิ้นที่อ้างเอกสารฉบับเดียวกันนับเป็นเหตุการณ์เดียวได้ ส่วนปัญหาที่พบจริงในหลายหน่วยงานเป็นหลักฐานของแบบแผนที่ควรสำรวจต่อ

**Opportunity Hypothesis** ต้องบอกว่าใครอาจมีโจทย์อะไร ทำไมตอนนี้ Betimes ช่วยได้อย่างไร และช่วงไหนเป็นข้ออนุมาน ความใหม่วัดกับรายการที่ทีมเคยบันทึกและให้คนยืนยันได้ ความใหม่อาจอยู่ที่ลูกค้ากลุ่มใหม่ รูปแบบบริการใหม่ หรือการนำความสามารถจาก Domain หนึ่งไปใช้กับอีก Domain

## 2. สถาปัตยกรรมล่าสุด

| องค์ประกอบ | หน้าที่และเทคโนโลยีที่เสนอ |
|---|---|
| Data Owner Console | React + TypeScript / FastAPI สำหรับตั้งแหล่ง ดูสถานะ ปรับ ontology และเปิดผลสกัดคู่หลักฐาน เจ้าของหนึ่งคนดูแลชุดข้อมูลทั้งชุดได้ |
| Source Registry | เก็บประเภทแหล่ง วิธีเก็บ automatic / agent-assisted / manual รอบตรวจ ผู้รับผิดชอบ วันที่ตรวจและดึงสำเร็จล่าสุด และ schema ที่ผูกกับแหล่ง |
| Ontology / Schema Registry | เก็บเวอร์ชันประเภทตัวตน ความสัมพันธ์ และ JSON Schema แยกตามถัง เช่น หน่วยงาน–ภารกิจ–ระบบ หรือข่าว–เหตุการณ์–ผู้เกี่ยวข้อง |
| Collection | API/RSS/Web ผ่าน connector ตามรอบ, Claude/AI Agent ช่วยค้นข่าวและส่ง URL ต้นทาง, คนกรอกฟอร์มหรืออัปโหลดเอกสารภายในเป็นหลัก |
| Ingestion API + Python Worker | ลงทะเบียนไฟล์ ตรวจซ้ำด้วย hash เข้าคิว เลือกเวอร์ชัน schema และเรียก Dify ข้อมูลจากฟอร์มที่ครบ schema อาจเข้า Human Review ได้โดยตรง |
| Dify Workflow API | รับไฟล์/ข้อความและ schema ที่เลือก แยกเอกสารทั่วไปกับเอกสารสแกน โดย workflow เรียก OCR ผ่านเครื่องมือหรือ HTTP API ได้ คืนข้อมูลมีโครงสร้างพร้อมข้อความและตำแหน่งหลักฐาน |
| Validation / Human Review | ตรวจ schema ด้วย Pydantic ตรวจว่าข้อความอ้างอิงอยู่ในต้นฉบับ ทำ normalization วันที่และชื่อย่อ จับคู่ตัวตนจากรหัสและบริบท ส่งคนทวนหากกำกวม |
| S3-compatible Object Storage | เก็บไฟล์ต้นฉบับและผลอ่านรายหน้าแยกเวอร์ชัน Worker เขียนไฟล์ลง S3 โดยตรง |
| PostgreSQL + pgvector | ดูแลถังรายประเภท ทะเบียนต้นทาง ประวัติ หลักฐานและ object keys, งานและผลวิเคราะห์ ค้นคำตรงและค้นปัญหาตามความหมาย |
| Graph Projection Worker | อ่าน Change Event ที่ผ่านการเผยแพร่จาก PostgreSQL แล้ว upsert โหนดและความสัมพันธ์เข้า Neo4j ด้วย ID คงที่ เก็บ Evidence ID สำหรับอ้างกลับ |
| Neo4j | Graph DB หลักของ Discovery Engine ใช้ Cypher ค้นความสัมพันธ์ข้าม Domain หลายทอด เช่น นโยบาย → ขั้นตอนงาน → หน่วยงาน → ปัญหา → ความสามารถ |
| Discovery Engine | Python คุมรอบสำรวจ เลือกจุดตั้งต้น เรียก SQL, pgvector, Cypher และ LLM ตามหน้าที่ ประกอบหลักฐานและบันทึกผล |
| GraphRAG | ส่วนเสริมบริบทก่อนสังเคราะห์ ทดลองเมื่อประเมินได้ว่าช่วยพบโอกาสหรือประกอบหลักฐานดีขึ้น |
| Analyst Workspace | Known Search และ Opportunity Inbox แสดงข้อสังเกต เส้นทาง หลักฐานก่อน/หลัง วันที่ ข้อขัดแย้ง และข้ออนุมาน |
| Operations | Scheduler, Job Queue, Retry, Run Log ใช้ PostgreSQL สำหรับสถานะงาน เก็บ ID การรันและเวอร์ชันโมเดล กฎ และ schema |

### เส้นเชื่อมที่ใช้เป็นข้อกำหนด

1. Data Owner Console → Source Registry → Collection Policy และ Ontology Registry → Worker → Dify Workflow
2. Connector / AI Agent / Manual → Ingestion API → คิวใน PostgreSQL → Python Worker
3. Worker → S3 สำหรับไฟล์ต้นฉบับและผลอ่านรายหน้า PostgreSQL เก็บ object key, hash และตำแหน่งหลักฐาน
4. Worker ↔ Dify → Validation / Human Review → PostgreSQL บันทึก Observation, Evidence และ Change Event ใน transaction เดียวกัน
5. PostgreSQL Change Event → Graph Projection Worker → Neo4j งานเขียนกราฟรันซ้ำได้โดยใช้ ID เดิม เก็บสถานะว่า projection ถึง event ไหนแล้ว ให้ Discovery รอกราฟตามทันเมื่อจำเป็น
6. Discovery → PostgreSQL/pgvector สำหรับประวัติ ความคล้าย และหลักฐาน → Neo4j ผ่าน Cypher สำหรับเส้นทาง → Evidence Assembly → Impact / Opportunity Synthesis
7. GraphRAG เสริมที่ Evidence Assembly · Discovery บันทึกผลใน PostgreSQL · FastAPI อ่านผลให้ Analyst Workspace

## 3. สัญญาข้อมูลขั้นต่ำ

| เรคคอร์ด | ฟิลด์ขั้นต่ำ |
|---|---|
| Source / Schema | source_id, type, mode, owner, schedule, schema_version, ontology_version |
| Document Version | document_version_id, source_id, url_or_object_key, hash, published_at, observed_at, supersedes_id |
| Observation | observation_id, document_version_id, entity_ids, type, text, event_or_effective_date, review_status, evidence_ids |
| Evidence Span | evidence_id, document_version_id, page_or_section, quote |
| Relationship | relationship_id, from_id, predicate, to_id, valid_from/to, basis, evidence_ids |
| Signal | signal_id, method, before_after_or_pattern, observation_ids, path_ids, evidence_ids, run_id |
| Opportunity | opportunity_id, customer_segment, problem, why_now, betimes_fit, opportunity_type, evidence_ids, counter_evidence_ids, inferences, open_questions |
| Analysis Run | run_id, trigger, as_of, schema/model/rule_versions, status |

แยกวันที่เผยแพร่ วันที่เหตุการณ์เกิดหรือมีผล และวันที่ระบบได้รับรู้ ช่องที่ไม่ทราบให้เก็บเป็น null ระบบต้องเก็บเวอร์ชันเก่าไว้สำหรับเทียบย้อนหลัง ข้อสังเกตที่ยังเข้าหมวดไม่ได้เก็บข้อความและหลักฐานไว้สำหรับรอบสำรวจถัดไป ระบบเริ่มด้วยพื้นที่ทำงานของทีมเดียวและข้อมูลภายในที่ทีมตกลงให้ใช้

## 4. วิธีทำ Unknown Discovery

| วิธีคิด | การทำงานของเครื่อง |
|---|---|
| Horizon Scanning + Sensemaking | เริ่มเองเมื่อมีข้อมูลเปลี่ยนหรือถึงรอบ เทียบเวอร์ชัน มองหาการเริ่มดำเนินงาน การเลื่อน หรือโจทย์ซ้ำจากแหล่งอิสระ ใช้ SQL + กฎ และ pgvector สำหรับจัดกลุ่มตามความหมาย |
| Open Discovery A → B → C | ให้เหตุการณ์ ข้อกำหนด หรือ Pain Point เป็น A แล้วใช้ Neo4j/Cypher สำรวจ B เช่น ภารกิจหรือขั้นตอนงาน ไปถึง C เช่น หน่วยงานหรือความสามารถอีก Domain จำกัดชนิด ทิศ และจำนวนทอด คืนหลักฐานทุกทอด |
| Futures Wheel | ใช้ LLM ไล่ผลกระทบชั้นแรกและชั้นถัดไป ใครต้องทำอะไรเพิ่ม งานนั้นทำให้เกิดภาระ ความเสี่ยง หรือความต้องการอะไร แยกข้อมูลกับการอนุมาน |
| Opportunity Recognition | ประกบความต้องการกับฐานของ Betimes จัดผลตามความใหม่ น้ำหนักหลักฐาน จังหวะ และความเหมาะสม เทียบรายการโอกาสเดิม และเปิดคิวสำรวจสำหรับเรื่องใหม่ที่หลักฐานยังน้อย |

เมื่อ Evidence Assembler รวมข้อสังเกตและเส้นทาง ให้ตรวจเหตุการณ์ซ้ำและค้นหลักฐานหักล้างด้วย ให้ LLM อ้างได้เฉพาะ Evidence ID ที่อยู่ในชุดข้อมูลเข้า และแสดงช่วงที่ยังสรุปไม่ได้ เช่น งบหรือความยินดีจ่าย

## 5. โจทย์ทำ Mock สำหรับทีม

**เสนอให้เริ่มจาก AI ภาครัฐ โดยใช้ข้อมูลสมมติทั้งหมด** ใช้ mock connector หรือไฟล์ fixture และใช้ผล Dify ที่เตรียมไว้ได้หากยังไม่ได้ต่อระบบจริง กรณี Unknown ควรสาธิตการค้นกราฟจริงด้วย Neo4j/Cypher บนข้อมูลชุดเล็ก เพื่อพิสูจน์จุดเชื่อมที่ทีมสนใจ

### ข้อมูลตั้งต้นพร้อมใช้

| ID | วันที่รับรู้ | ข้อมูลสมมติและหลักฐาน |
|---|---|---|
| E01 | 2026-05-01 | แผน AI ฉบับร่าง หน้า 2 ระบุว่า “อยู่ระหว่างกำหนดวันเริ่มนำร่อง” |
| E02 | 2026-06-01 | แผน AI ฉบับใหม่ หน้า 3 ระบุว่า “กองกำกับระบบเป็นเจ้าภาพ เริ่มนำร่อง 1 กันยายน 2569” |
| E03 | 2026-06-04 | บันทึก Postsales หน่วยงาน A ข้อ 2 ระบุว่า “เตรียมชุดหลักฐานใหม่หลังอัปเดตรุ่นโมเดล” |
| E04 | 2026-06-07 | บันทึก Presales หน่วยงาน B ข้อ 1 ระบุว่า “ต้องรวบรวมผลประเมินซ้ำทุกครั้งที่เปลี่ยนโมเดล” |
| E05 | 2026-06-08 | บันทึกผลงาน Betimes ข้อ 3 ระบุว่า “ทีมมีประสบการณ์ AI Gateway และจัดชุดหลักฐานประกอบการประเมิน” |
| E06 | 2026-06-09 | ข่าวสรุปที่อ้าง E02 ให้นับเป็นแหล่งเล่าเหตุการณ์เดียวกัน |
| E07 | 2026-06-10 | บันทึกหน่วยงาน C ระบุว่า “การแก้ค่าตั้งเล็กน้อยไม่ต้องประเมินใหม่” ใช้ทดสอบข้อจำกัดของการตีความ |

Graph fixture ให้มีโหนด `Pilot Plan`, `AI System Review`, `Agency A`, `Agency B`, `Evidence Rework` และ `Betimes Assessment Capability` สร้างความสัมพันธ์ที่ตรวจย้อนกลับได้จาก E01–E07 หากความสัมพันธ์ใดเป็นข้ออนุมาน ให้ติดป้ายและบอกหลักฐานที่ใช้

### หน้าจอที่ควรสาธิต

1. **Owner Console** เพิ่มแหล่ง manual กับ agent-assisted เลือก schema เวอร์ชัน และดูเวลารับข้อมูลล่าสุด
2. **Ingestion / Review** แสดงไฟล์ต้นฉบับ ผลสกัด และการทวนก่อนเผยแพร่ พร้อมสถานะการเขียน PostgreSQL และ Graph Projection
3. **Discovery Inbox** เริ่มจากปุ่มจำลองรอบสำรวจหรือ Change Event โดยผู้ใช้ไม่ต้องป้อนคำถามธุรกิจ
4. **Opportunity Detail** แสดง Before/After, โจทย์ซ้ำข้ามหน่วยงาน, เส้นทางจาก Neo4j, ข้อจำกัดจาก E07 และหลักฐานเปิดย้อนกลับได้
5. **Known Search** ตัวอย่าง “หน่วยงานไหนมีภาระจัดทำหลักฐานซ้ำหลังปรับโมเดล” ใช้ข้อมูลเดียวกับ Unknown

### เกณฑ์ตรวจ Mock

- ตัดข้อมูล ณ 31 พฤษภาคม ระบบยังไม่รายงานว่ามีวันเริ่ม เมื่อรันถึง 1 มิถุนายนต้องเห็น Signal เพิ่มเจ้าภาพและวันเริ่ม
- รันถึง 10 มิถุนายน ระบบพบ Pain Point ซ้ำใน A และ B และไม่ใช้ E06 เพิ่มจำนวนเหตุการณ์
- แสดงเส้นทาง Cypher พร้อม Evidence ID อย่างน้อยหนึ่งเส้นทางจากแผนผ่านขั้นตอนประเมินไปถึงโจทย์และความสามารถที่เกี่ยวข้อง
- สร้างสมมติฐาน “บริการจัดการหลักฐาน AI ตามรอบเปลี่ยนระบบ” พร้อมระบุว่าขอบเขตการเปลี่ยนที่ต้องประเมินและความยินดีจ่ายยังต้องตรวจ
- นำเข้าและรันงานซ้ำแล้วไม่สร้างโหนด ข้อสังเกต หรือรายการโอกาสเดิมเพิ่มโดยไม่มีเหตุผล
- ผลค้นย้อนหลังไม่ใช้ข้อมูลที่เข้าหลังวันตัด เปรียบเทียบกับการให้ LLM สรุปข้อมูลชุดเดียวกันและ Known Search แล้วให้ทีมประเมินว่าเรื่องที่ค้นพบเพิ่มใหม่และมีหลักฐานพอหรือไม่

## 6. ภาพและแหล่งอ่านประกอบ

ภาพล่าสุดใช้ดูโครงสร้างหลัก คำอธิบายเส้นเชื่อมในหัวข้อ 2 ใช้เป็นข้อกำหนด เพราะภาพยังวาดเส้น Cypher ไปทาง PostgreSQL และมีเส้นไฟล์ S3–PostgreSQL ที่สื่อผิด เส้น Cypher ที่ถูกต้องคือ Open Discovery ↔ Neo4j ส่วน Worker เป็นผู้เขียนไฟล์ลง S3 และ PostgreSQL เก็บข้อมูลอ้างอิง

- [ภาพกรอบ News-to-Biz](diagrams/01-framework.png)
- [ภาพเน้น Signal](diagrams/02-signal-highlight.png)
- [ภาพขยาย Signal](diagrams/03-signal-examples.png)
- [ภาพ Known Search และ Unknown Discovery](diagrams/04-unknown-discovery.png)
- [ภาพสถาปัตยกรรมพร้อม Data Owner และ Dify](diagrams/05-system-architecture.png)
- [ภาพสถาปัตยกรรมล่าสุดพร้อมเส้นจัดเก็บ](diagrams/06-data-architecture.png)
- [European Commission ESPAS Horizon Scanning](https://knowledge-for-policy.ec.europa.eu/projects-activities/espas-horizon-scanning_en)
- [Open Discovery และ ABC Model](https://pmc.ncbi.nlm.nih.gov/articles/PMC7924697/)
- [UK Futures Toolkit และ Futures Wheel](https://www.gov.uk/government/publications/futures-toolkit-for-policy-makers-and-analysts/the-futures-toolkit-html)
- [Robert Baron — Opportunity Recognition as Pattern Recognition](https://journals.aom.org/doi/10.5465/AMP.2006.19873412)
- [Neo4j Cypher Path Patterns](https://neo4j.com/docs/cypher-manual/current/patterns/reference/variable-length-paths/)
- [Microsoft GraphRAG](https://microsoft.github.io/graphrag/)
- [Dify API](https://docs.dify.ai/en/api-reference/guides/get-started)

ภาพประกอบอยู่ในโฟลเดอร์ diagrams เปิดได้จากไฟล์ที่แตก ZIP แล้ว

