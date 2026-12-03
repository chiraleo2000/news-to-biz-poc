"""Curated showcase items for ``POST /v1/demo/seed-showcase``.

Every item links to a real, public landing page of the named source so the console can show a working
"open source" link for each ingestion channel. The body text is a short *briefing written for the demo* (it names
the themes we watch on that page); it is not a copy of any article.
"""

from __future__ import annotations

from typing import Any

_NOTE = "ตัวอย่างสรุปเพื่อสาธิตระบบ (Showcase) — ไม่ใช่การคัดลอกบทความ ให้เปิดลิงก์ต้นทางเพื่อตรวจสอบข้อมูลจริง"


def _item(
    item_id: str, source_id: str, doc_type: str, bucket: str, channel: str, provider: str, url: str, title: str, text: str
) -> dict[str, Any]:
    return {
        "id": item_id,
        "source_id": source_id,
        "type": doc_type,
        "bucket": bucket,
        "channel": channel,
        "provider": provider,
        "url": url,
        "title": title,
        "text": f"{text}\n\nแหล่งอ้างอิง: {url}\n{_NOTE}",
    }


SHOWCASE_ITEMS: list[dict[str, Any]] = [
    # Official Gov / Law pages (catalog collector)
    _item("SHW-MDES", "SRC-GOV", "agency", "policy", "collector", "catalog", "https://www.mdes.go.th/",
          "[Showcase] กระทรวงดิจิทัลฯ — ติดตามนโยบาย AI Governance และการคุ้มครองข้อมูล",
          "หน้าแรกของกระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม (ดศ.) ใช้ติดตามประกาศนโยบายด้าน AI Governance, "
          "การกำกับดูแลแพลตฟอร์มดิจิทัล และแนวทาง PDPA สำหรับหน่วยงานรัฐ สัญญาณที่เฝ้าดูคือประกาศใหม่ที่ระบุ "
          "เจ้าภาพ งบประมาณนำร่อง และกำหนดเวลา เพื่อประเมินโอกาสโครงการเฝ้าระวัง Deepfake และระบบทบทวน AI"),
    _item("SHW-NCSA", "SRC-GOV", "agency", "policy", "collector", "catalog", "https://www.ncsa.or.th/",
          "[Showcase] สกมช. (NCSA) — ภัยคุกคามไซเบอร์และมาตรการหน่วยงานโครงสร้างพื้นฐานสำคัญ",
          "เว็บไซต์สำนักงานคณะกรรมการการรักษาความมั่นคงปลอดภัยไซเบอร์แห่งชาติ (สกมช.) ใช้ติดตามประกาศ "
          "แนวปฏิบัติ และข่าวภัยคุกคามไซเบอร์ เช่น Cybercrime, Ransomware และการตั้ง SOC ของหน่วยงาน CII "
          "เพื่อเชื่อมโยงกับขีดความสามารถด้าน SOC / SIEM และงานบริการหลังการขาย"),
    _item("SHW-RKJ", "SRC-LAW", "law", "laws", "collector", "catalog", "https://ratchakitcha.soc.go.th/",
          "[Showcase] ราชกิจจานุเบกษา — ติดตามกฎหมายและประกาศที่เกี่ยวข้องกับดิจิทัล",
          "เว็บไซต์ราชกิจจานุเบกษาใช้ตรวจสอบกฎหมาย พระราชกฤษฎีกา และประกาศใหม่ที่เกี่ยวกับ PDPA, ธุรกรรมอิเล็กทรอนิกส์ "
          "และความมั่นคงปลอดภัยไซเบอร์ ระบบจะเทียบการแก้ไขกับฉบับก่อนหน้าเพื่อสร้าง Regulatory Delta "
          "และชี้ว่าหน่วยงานใดต้องปรับระบบหรือจัดซื้อเพิ่ม"),
    _item("SHW-ETDA", "SRC-GOV", "agency", "policy", "collector", "catalog", "https://www.etda.or.th/",
          "[Showcase] ETDA — มาตรฐานธุรกรรมอิเล็กทรอนิกส์และแนวทางใช้ AI",
          "เว็บไซต์สำนักงานพัฒนาธุรกรรมทางอิเล็กทรอนิกส์ (ETDA) ใช้ติดตามมาตรฐาน แนวปฏิบัติด้าน AI Governance "
          "และตัวชี้วัดดิจิทัล เพื่อประเมินความต้องการระบบตรวจสอบหลักฐานและการให้บริการตามมาตรฐาน ISO 27001"),
    # Tech / AI RSS
    _item("SHW-BLOGNONE", "SRC-RSS-01", "news", "technology", "collector", "rss", "https://www.blognone.com/",
          "[Showcase] Blognone — ข่าวเทคโนโลยีและ Cloud / AI Agent ในไทย",
          "ฟีดข่าวเทคโนโลยีจาก Blognone ใช้จับแนวโน้ม Cloud, AI Agent, LLM และ Zero Trust "
          "ที่เริ่มถูกกล่าวถึงซ้ำ เพื่อให้ทีมขายเห็นคำที่กำลังมาแรงก่อนที่จะปรากฏในเอกสารจัดซื้อ"),
    _item("SHW-TTT", "SRC-AI", "news", "technology", "collector", "rss", "https://www.techtalkthai.com/",
          "[Showcase] TechTalkThai — Cybersecurity, SOC และ Data Platform",
          "ฟีดข่าวองค์กรจาก TechTalkThai ใช้ติดตามหัวข้อ SOC, SIEM, Data Platform และ GPU สำหรับงาน AI "
          "รวมถึงข่าวพาร์ทเนอร์และผลิตภัณฑ์ที่เกี่ยวข้องกับโครงการ Enterprise"),
    _item("SHW-OPENAI", "SRC-AI", "news", "technology", "collector", "rss", "https://openai.com/news/",
          "[Showcase] OpenAI News — ความเคลื่อนไหวด้าน LLM และ AI Agent",
          "หน้าข่าวของ OpenAI ใช้ติดตามพัฒนาการด้าน LLM, AI Agent และความปลอดภัยของโมเดล "
          "เพื่อชี้ว่าความสามารถ AI Gateway และการทบทวนระบบ AI ของ Betimes ควรปรับให้ทันเทคโนโลยีใหม่"),
    # Cyber threat monitors (TinyFish / web monitor webhooks)
    _item("SHW-THAICERT", "SRC-WEB-01", "news", "news", "webhook", "tinyfish", "https://www.thaicert.or.th/",
          "[Showcase] ThaiCERT — เฝ้าระวังภัยคุกคามไซเบอร์ (Web Monitor)",
          "ผลจาก Web Monitor ที่เฝ้าหน้าเตือนภัยของ ThaiCERT เพื่อจับการประกาศช่องโหว่ Phishing และ Ransomware "
          "ที่กระทบหน่วยงานไทย พร้อมจัดกลุ่มเป็น Cybercrime เพื่อเสนอบริการ SOC และ Incident Response"),
    _item("SHW-CISA", "SRC-WEB-01", "news", "news", "webhook", "tinyfish",
          "https://www.cisa.gov/news-events/cybersecurity-advisories",
          "[Showcase] CISA Advisories — คำเตือนความปลอดภัยไซเบอร์ระดับสากล",
          "Web Monitor ติดตามหน้า Cybersecurity Advisories ของ CISA เพื่อเทียบภัยคุกคามสากลกับระบบของลูกค้า "
          "เช่น ช่องโหว่ API, Malware และ Zero Trust แล้วส่งสัญญาณให้ทีม Postsales ตรวจสอบสัญญา MA"),
    # AI agent brief
    _item("SHW-DGA-AGENT", "SRC-GOV-AI", "agent_summary", "policy", "agent", "agent", "https://www.dga.or.th/",
          "[Showcase] AI Agent Brief — DGA และบริการรัฐดิจิทัล",
          "สรุปจาก AI Agent ที่อ่านเว็บไซต์สำนักงานพัฒนารัฐบาลดิจิทัล (DGA) เกี่ยวกับแพลตฟอร์มกลางภาครัฐ, "
          "Cloud ภาครัฐ และ Data Governance โดยสรุปว่ามีโอกาสต่อโครงการเดิมและโครงการใหม่ที่ต้องใช้ AI Gateway"),
    # LINE group alert
    _item("SHW-LINE-ALERT", "SRC-NEWS-03", "line", "news", "line", "line-webhook", "https://www.thaicert.or.th/",
          "[Showcase][LINE:Cybercrime-HR] แจ้งเตือนจากกลุ่มไลน์ — มิจฉาชีพใช้ Deepfake",
          "[LINE Cybercrime-HR / analyst] เพื่อนในกลุ่มแจ้งว่ามีมิจฉาชีพออนไลน์ใช้ Deepfake ปลอมเสียงผู้บริหาร "
          "ให้โอนเงิน ควรตรวจสอบกับ ThaiCERT และเตรียมเสนอระบบตรวจจับ Deepfake ให้ลูกค้า"),
]
