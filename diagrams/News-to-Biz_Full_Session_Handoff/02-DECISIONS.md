# ข้อสรุปที่ใช้ส่งต่อทีม Dev

| เรื่อง | ข้อสรุป |
|---|---|
| คุณค่าหลัก | Unknown Discovery เริ่มจากข้อมูลใหม่หรือเวลา ไม่ต้องป้อนโจทย์นำ · Known Search เป็นอีกช่องทาง |
| การรวบรวม | API/RSS/Web, Claude/AI Agent ส่งข่าวและ URL, คนกรอกหรืออัปโหลดข้อมูลภายใน |
| เจ้าของข้อมูล | แต่ละถังมี Owner, Sources, Schema/Ontology · คนเดียวรับหลายบทบาทได้ |
| ถังภายนอก | News, Trend, Agenda, Policy, Budget, Technology, Market |
| ฐาน Betimes | Domain, Agency, Laws, Presales, Postsales, Capability, Partners |
| งานสกัด | Python Worker → Dify Parse/OCR/LLM → ตรวจ/ทวน → Publish |
| การจัดเก็บ | Worker เขียนต้นฉบับและผลอ่านไป S3 · PostgreSQL เก็บไฟล์อ้างอิง หลักฐาน ประวัติ คิวงานและผล |
| Discovery Graph | PostgreSQL event → Graph Projection → Neo4j · Open Discovery ใช้ Cypher กับ Neo4j |
| GraphRAG | ส่วนเสริม Evidence Assembly ก่อนสังเคราะห์ เมื่อผลทดลองชี้ว่าช่วยเพิ่มคุณภาพ |
| ผลลัพธ์ | สมมติฐานพร้อมหลักฐานลงวันที่ เส้นทางและข้ออนุมาน · รุ่นหลังเพิ่มการตรวจลูกค้าและวงจรเรียนรู้ |

## เริ่ม PoC

1. ใช้ fixture AI ภาครัฐและข้อมูลตามวันตัด เพื่อทดสอบก่อน/หลัง ข่าวซ้ำ ปัญหาข้ามหน่วยงาน และข้อยกเว้น
2. ทำ intake แบบฟอร์มหรือ JSON, PostgreSQL, Graph Projection และ Neo4j/Cypher จริง
3. แสดงว่า Unknown เริ่มได้โดย query ว่าง และผลลัพธ์อ้างหลักฐานแต่ละทอดได้ ทดสอบด้วยการถอนหลักฐานหรือความสัมพันธ์สำคัญ
4. เปิด [สเปกและ PoC](deliverables/News-to-Biz_Engineering_Spec_and_PoC_v0.1.zip) แล้วเริ่มจากไฟล์ 00, 01 และ 10

## กรอบอ้างอิง

- [ESPAS Horizon Scanning](https://knowledge-for-policy.ec.europa.eu/projects-activities/espas-horizon-scanning_en)
- [Literature-Based Discovery และ ABC Model](https://pmc.ncbi.nlm.nih.gov/articles/PMC7924697/)
- [UK Futures Toolkit และ Futures Wheel](https://www.gov.uk/government/publications/futures-toolkit-for-policy-makers-and-analysts/the-futures-toolkit-html)
- [Opportunity Recognition as Pattern Recognition](https://journals.aom.org/doi/10.5465/AMP.2006.19873412)
- [Neo4j Cypher Path Patterns](https://neo4j.com/docs/cypher-manual/current/patterns/reference/variable-length-paths/)
- [Microsoft GraphRAG](https://microsoft.github.io/graphrag/)
- [Dify API](https://docs.dify.ai/en/api-reference/guides/get-started)
