from __future__ import annotations

import logging
import os

from n2b_shared.config import get_settings
from n2b_shared.db import get_conn
from n2b_shared.neo4j_init import get_neo4j_driver
from n2b_shared.security import hash_password
from n2b_shared.storage import put_json
from psycopg.types.json import Jsonb

from .auth import hash_api_key
from .catalog_data import load_partners, load_source_catalog

logger = logging.getLogger(__name__)

DEV_AGENT_KEY = os.environ.get("N2B_DEV_AGENT_KEY", "n2b_dev_agent_key_001")
DEV_MCP_KEY = os.environ.get("N2B_DEV_MCP_KEY", "n2b_dev_mcp_key_001")


def _seed_demo_users(cur) -> None:
    s = get_settings()
    demo_users = [
        (
            "USR-ADMIN-01",
            "admin@betimes.local",
            "Somchai Admin",
            "admin",
            s.DEMO_ADMIN_PASSWORD or "AdminDemo!2026",
        ),
        (
            "USR-USER-01",
            "user@betimes.local",
            "Nida Analyst",
            "user",
            s.DEMO_USER_PASSWORD or "UserDemo!2026",
        ),
        (
            "USR-VIEWER-01",
            "viewer@betimes.local",
            "Arthit Executive",
            "viewer",
            s.DEMO_VIEWER_PASSWORD or "ViewerDemo!2026",
        ),
    ]
    for uid, email, name, role, raw_pw in demo_users:
        cur.execute("SELECT 1 FROM users WHERE user_id = %s", (uid,))
        if not cur.fetchone():
            cur.execute(
                """
                INSERT INTO users (user_id, email, display_name, role, password_hash, is_active)
                VALUES (%s, %s, %s, %s, %s, TRUE)
                ON CONFLICT (email) DO NOTHING
                """,
                (uid, email, name, role, hash_password(raw_pw)),
            )


def _seed_internal_base(cur) -> None:
    internal_seed = [
        (
            "LAW-PDPA-2019",
            "laws",
            "F-LAW-001",
            "พ.ร.บ.คุ้มครองข้อมูลส่วนบุคคล พ.ศ. 2562 (PDPA)",
            "admin01",
            "internal/laws/pdpa-2019.json",
            {
                "law_id": "LAW-PDPA-2019",
                "title": "พ.ร.บ.คุ้มครองข้อมูลส่วนบุคคล พ.ศ. 2562",
                "year": 2019,
                "status": "in_force",
                "sections": [
                    {
                        "section_no": "37",
                        "heading": "หน้าที่ผู้ควบคุมข้อมูลส่วนบุคคล",
                        "text": "ผู้ควบคุมข้อมูลส่วนบุคคลต้องจัดให้มีมาตรการรักษาความมั่นคงปลอดภัยที่เหมาะสม เพื่อป้องกันการสูญหาย เข้าถึง ใช้ เปลี่ยนแปลง แก้ไข หรือเปิดเผยข้อมูลส่วนบุคคลโดยปราศจากอำนาจ",
                        "effective_date": "2022-06-01",
                    }
                ],
            },
        ),
        (
            "STD-ISO27001",
            "standards",
            "F-STD-001",
            "ISO/IEC 27001:2022 ISMS Requirements",
            "admin01",
            "internal/standards/iso27001.json",
            {
                "standard_id": "STD-ISO27001",
                "body": "ISO/IEC",
                "version": "2022",
                "controls": [
                    {"control_id": "A.5.1", "text": "นโยบายความมั่นคงปลอดภัยสารสนเทศ", "level": "org"}
                ],
                "applies_to": ["cyber", "cloud", "ai"],
            },
        ),
        (
            "PRE-0091",
            "presales",
            "F-0091",
            "TOR ระบบเฝ้าระวัง Deepfake และ SOC (ดศ.)",
            "user@betimes.local",
            "internal/presales/F-0091.json",
            {
                "opp_id": "OPP-2570-014",
                "agency_id": "ORG-DE",
                "title": "ระบบเฝ้าระวัง Deepfake",
                "stage": "pre-TOR",
                "budget": 12000000,
                "fiscal_year": 2027,
                "requirements": ["SOC", "AI detect", "Deepfake", "สกมช."],
            },
        ),
        (
            "POST-0014",
            "postsales",
            "F-POST-014",
            "สัญญาดูแลระบบ SOC & SIEM (ดศ. / ORG-DE)",
            "user@betimes.local",
            "internal/postsales/CUS-014.json",
            {
                "customer_id": "CUS-014",
                "agency_id": "ORG-DE",
                "system_id": "SYS-SOC-02",
                "tech_stack": ["SIEM", "EDR", "AI Gateway"],
                "sla": "24x7 / 4h",
                "ma_end_date": "2027-06-30",
            },
        ),
        (
            "PTN-007",
            "partners",
            "F-PTN-007",
            "ABC Cyber Co. (SOC / DFIR Consortium Partner)",
            "user@betimes.local",
            "internal/partners/PTN-007.json",
            {
                "partner_id": "PTN-007",
                "name": "ABC Cyber Co.",
                "domain": "cyber",
                "capabilities": ["SOC", "DFIR", "Deepfake Forensics"],
                "certifications": ["ISO 27001"],
                "consortium_fit": 0.85,
            },
        ),
        (
            "CAP-BETIMES-AI-GW",
            "capability",
            "F-CAP-001",
            "Betimes AI Gateway & Assessment Evidence Kit",
            "user@betimes.local",
            "internal/capability/CAP-001.json",
            {
                "capability_id": "CAP-BETIMES-AI-GW",
                "name": "Betimes AI Gateway & Evidence Pack",
                "domain": "ai-governance",
                "keywords": ["AI Gateway", "ชุดหลักฐาน", "Deepfake", "ประเมินระบบ AI"],
            },
        ),
        (
            "AGY-ORG-NCSA",
            "agency",
            "F-AGY-001",
            "สำนักงานคณะกรรมการการรักษาความมั่นคงปลอดภัยไซเบอร์แห่งชาติ (สกมช.)",
            "user@betimes.local",
            "internal/agency/ORG-NCSA.json",
            {
                "agency_id": "ORG-NCSA",
                "name": "สกมช. (NCSA)",
                "aliases": ["NCSA", "สกมช.", "สำนักงานคณะกรรมการการรักษาความมั่นคงปลอดภัยไซเบอร์แห่งชาติ"],
                "mandate": "กำกับดูแลความมั่นคงไซเบอร์และภัยคุกคาม Deepfake ระดับชาติ",
            },
        ),
        (
            "DOM-GOV-AI-CYBER",
            "domain",
            "F-DOM-001",
            "โดเมน AI ภาครัฐและความมั่นคงปลอดภัยไซเบอร์",
            "user@betimes.local",
            "internal/domain/DOM-001.json",
            {
                "domain_id": "DOM-GOV-AI-CYBER",
                "name": "ระบบราชการ เครือข่าย และความปลอดภัยไซเบอร์",
                "focus_topics": ["e-Government", "Network", "Cybersecurity", "PDPA", "Deepfake"],
                "profile": "ผลงานติดตั้งระบบให้หน่วยงานรัฐและมูลนิธิ พร้อมบริการเครือข่ายและความปลอดภัย",
            },
        ),
        (
            "PRE-NET-MOE",
            "presales",
            "F-PRE-NET",
            "ข้อเสนอติดตั้งเครือข่ายและความปลอดภัยให้กลุ่มสถานศึกษา",
            "user@betimes.local",
            "internal/presales/PRE-NET-MOE.json",
            {
                "agency": "กระทรวงศึกษาธิการ / สถานศึกษา",
                "stage": "ก่อนเสนอราคา",
                "need": "เครือข่ายเสถียรและเฝ้าระวังภัยไซเบอร์สำหรับระบบเรียนออนไลน์",
                "services": ["ติดตั้งเครือข่าย", "ไฟร์วอลล์", "ดูแลหลังส่งมอบ"],
            },
        ),
        (
            "POST-MA-FOUNDATION",
            "postsales",
            "F-POST-MA",
            "สัญญาดูแลระบบให้มูลนิธิและหน่วยงานที่ติดตั้งแล้ว",
            "user@betimes.local",
            "internal/postsales/POST-MA.json",
            {
                "customer": "มูลนิธิและหน่วยงานรัฐที่ใช้งานอยู่",
                "covers": ["เครือข่าย", "ความปลอดภัยไซเบอร์", "ระบบงานที่พัฒนาให้"],
                "renewal": "ใกล้ครบรอบดูแลรายปี",
            },
        ),
        (
            "CAP-EGOV-NET",
            "capability",
            "F-CAP-NET",
            "ติดตั้งระบบราชการ เครือข่าย และความปลอดภัย",
            "user@betimes.local",
            "internal/capability/CAP-EGOV-NET.json",
            {
                "name": "e-Government, Network และ Cybersecurity",
                "delivered": [
                    "ระบบงานให้หน่วยงานรัฐและมูลนิธิ",
                    "ติดตั้งและดูแลเครือข่าย",
                    "ประเมินและป้องกันภัยไซเบอร์",
                ],
            },
        ),
        (
            "AGY-ORG-DE",
            "agency",
            "F-AGY-DE",
            "กระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม",
            "user@betimes.local",
            "internal/agency/ORG-DE.json",
            {
                "agency_id": "ORG-DE",
                "name": "กระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม",
                "mandate": "นโยบายดิจิทัล คลาวด์ภาครัฐ และความปลอดภัยข้อมูล",
            },
        ),
    ]
    for rec_id, db_target, file_id, title, owner, s3_key, fields in internal_seed:
        put_json("internal", s3_key.removeprefix("internal/"), fields)
        cur.execute(
            """
            INSERT INTO internal_records (
                record_id, db_target, file_id, version, owner, s3_key, title, fields, parsed_file, status
            )
            VALUES (%s, %s, %s, 1, %s, %s, %s, %s, %s, 'stored')
            ON CONFLICT (record_id) DO UPDATE SET
                title = EXCLUDED.title,
                fields = EXCLUDED.fields,
                status = 'stored'
            """,
            (
                rec_id,
                db_target,
                file_id,
                owner,
                s3_key,
                title,
                Jsonb(fields),
                Jsonb({"file_id": file_id, "pages": [{"page": 1, "text": title}]}),
            ),
        )
    for partner in load_partners():
        rec_id = str(partner["id"])
        title = str(partner["name"])
        fields = {
            "partner_id": rec_id,
            "name": title,
            "services": partner.get("services"),
            "strengths": partner.get("strengths"),
            "role": partner.get("role"),
        }
        s3_key = f"internal/partners/{rec_id}.json"
        put_json("internal", s3_key.removeprefix("internal/"), fields)
        cur.execute(
            """
            INSERT INTO internal_records (
                record_id, db_target, file_id, version, owner, s3_key, title, fields, parsed_file, status
            )
            VALUES (%s, 'partners', %s, 1, 'system', %s, %s, %s, %s, 'stored')
            ON CONFLICT (record_id) DO UPDATE SET
                title = EXCLUDED.title,
                fields = EXCLUDED.fields,
                status = 'stored'
            """,
            (
                rec_id,
                rec_id,
                s3_key,
                title,
                Jsonb(fields),
                Jsonb({"file_id": rec_id, "pages": [{"page": 1, "text": title}]}),
            ),
        )


def _project_internal_neo4j() -> None:
    try:
        driver = get_neo4j_driver()
        with driver, driver.session() as session:
            session.run(
                """
                    MERGE (de:Entity:Actor:Agency {canonical_id: 'ORG-DE'})
                      SET de.name = 'กระทรวงดิจิทัลเพื่อเศรษฐกิจและสังคม (ดศ.)', de.bucket = 'agency'
                    MERGE (ncsa:Entity:Actor:Agency {canonical_id: 'ORG-NCSA'})
                      SET ncsa.name = 'สกมช. (NCSA)', ncsa.bucket = 'agency'
                    MERGE (cap:Entity:Capability {canonical_id: 'CAP-BETIMES-AI-GW'})
                      SET cap.name = 'Betimes AI Gateway & Assessment Evidence', cap.bucket = 'capability'
                    MERGE (opp:Entity:Project {canonical_id: 'OPP-2570-014'})
                      SET opp.name = 'ระบบเฝ้าระวัง Deepfake (12M THB)', opp.bucket = 'presales'
                    MERGE (ptn:Entity:Partner {canonical_id: 'PTN-CFI'})
                      SET ptn.name = 'CFI', ptn.bucket = 'partners'
                    MERGE (stn:Entity:Partner {canonical_id: 'PTN-STN'})
                      SET stn.name = 'STntelligence', stn.bucket = 'partners'
                    MERGE (de)-[:SPONSORS]->(opp)
                    MERGE (cap)-[:SUPPORTS]->(opp)
                    MERGE (ptn)-[:CONSORTIUM_WITH]->(cap)
                    """
            ).consume()
    except Exception as exc:
        logger.warning("Internal Neo4j baseline projection skipped: %s", exc)


def seed_defaults() -> None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            _seed_demo_users(cur)

            catalog = load_source_catalog()
            connections = [
                (
                    "CONN-UPLOAD-01",
                    "ส่งเอกสารจากเครื่อง",
                    "upload",
                    "internal",
                    "",
                    [],
                    "internal://upload",
                    None,
                    ["ingest:write"],
                    5000,
                    "active",
                ),
            ]
            for pipe in catalog["pipelines"]:
                urls = [item["url"] for item in pipe["active"]]
                connections.append(
                    (
                        pipe["conn_id"],
                        pipe["label"],
                        "web",
                        "catalog",
                        pipe["hub_url"],
                        urls,
                        f"catalog://{pipe['id']}",
                        None,
                        ["ingest:write"],
                        2000,
                        "active",
                    )
                )
            connections.extend(
                [
                    (
                        "CONN-AGENT-01",
                        "ช่องทางผู้ช่วยอัตโนมัติ",
                        "agent",
                        "internal",
                        "http://api:8000/v1/ingest",
                        [],
                        "internal://agent",
                        hash_api_key(DEV_AGENT_KEY),
                        ["ingest:write"],
                        1000,
                        "active",
                    ),
                    (
                        "CONN-MCP-01",
                        "ช่องทางเครื่องมือเชื่อมต่อ",
                        "mcp",
                        "internal",
                        "http://mcp-ingest:8101/mcp",
                        [],
                        "internal://mcp",
                        hash_api_key(DEV_MCP_KEY),
                        ["ingest:write"],
                        1000,
                        "active",
                    ),
                    (
                        "CONN-RSS-01",
                        "ตัวดึง RSS คงที่",
                        "collector",
                        "rss",
                        "https://hnrss.org/frontpage",
                        [],
                        "internal://rss",
                        None,
                        ["ingest:write"],
                        2000,
                        "active",
                    ),
                    (
                        "CONN-SEARCH-01",
                        "ค้นเว็บโอเพนซอร์ส",
                        "searxng",
                        "keyword_search",
                        "http://searxng:8080",
                        [],
                        "internal://searxng",
                        None,
                        ["ingest:write"],
                        500,
                        "active",
                    ),
                ]
            )
            for c in connections:
                cur.execute(
                    """
                    INSERT INTO connections (
                        conn_id, name, type, provider, endpoint, seed_urls,
                        secret_ref, api_key_hash, scopes, daily_quota, status, last_test_result
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'ok')
                    ON CONFLICT (conn_id) DO UPDATE SET
                        name = EXCLUDED.name,
                        type = EXCLUDED.type,
                        provider = EXCLUDED.provider,
                        endpoint = EXCLUDED.endpoint,
                        seed_urls = EXCLUDED.seed_urls,
                        status = EXCLUDED.status,
                        last_test_result = 'ok'
                    """,
                    (
                        c[0],
                        c[1],
                        c[2],
                        c[3],
                        c[4],
                        Jsonb(c[5]),
                        c[6],
                        c[7],
                        Jsonb(c[8]),
                        c[9],
                        c[10],
                    ),
                )

            cur.execute(
                """
                UPDATE connections
                SET status = 'retired',
                    endpoint = '',
                    seed_urls = '[]'::jsonb,
                    name = 'แหล่งตัวอย่างเดิม (ปิดใช้)'
                WHERE conn_id = 'CONN-NEWS-03'
                   OR endpoint ILIKE '%example.th%'
                   OR seed_urls::text ILIKE '%example.th%'
                """
            )

            sources = [
                ("SRC-UPLOAD-01", "CONN-UPLOAD-01", "เอกสารที่ผู้ใช้ส่งเอง", "report", "technology", "internal", None),
            ]
            for pipe in catalog["pipelines"]:
                sources.append(
                    (
                        pipe["source_id"],
                        pipe["conn_id"],
                        pipe["label"],
                        pipe["type"],
                        pipe["bucket"],
                        "catalog",
                        "0 */6 * * *",
                    )
                )
            sources.extend(
                [
                    ("SRC-RSS-01", "CONN-RSS-01", "Hacker News RSS", "news", "technology", "rss", "*/30 * * * *"),
                    ("SRC-SEARCH-01", "CONN-SEARCH-01", "ค้นจากคำสำคัญ", "news", "technology", "keyword_search", "15 */6 * * *"),
                ]
            )
            for s in sources:
                cur.execute(
                    """
                    INSERT INTO source_configs (
                        source_id, conn_id, name, type, bucket, provider,
                        schedule_cron, keyword_set_id, policy_id, retention,
                        status, approved_by, approved_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'KW-01', 'POL-01', '365d', 'active', 'admin@betimes.local', NOW())
                    ON CONFLICT (source_id) DO UPDATE SET
                        conn_id = EXCLUDED.conn_id,
                        name = EXCLUDED.name,
                        type = EXCLUDED.type,
                        bucket = EXCLUDED.bucket,
                        provider = EXCLUDED.provider,
                        status = 'active',
                        approved_by = 'admin@betimes.local',
                        approved_at = NOW()
                    """,
                    s,
                )
            cur.execute(
                """
                UPDATE source_configs
                SET status = 'retired', name = 'แหล่งตัวอย่างเดิม (ปิดใช้)'
                WHERE name ILIKE '%example%'
                  AND source_id NOT IN ('SRC-NEWS-03', 'SRC-GOV-AI', 'SRC-LAW-01')
                """
            )
            for demo_source in (
                ("SRC-NEWS-03", "CONN-AGENT-01", "ข่าวตัวอย่างสำหรับ agent", "news", "news"),
                ("SRC-GOV-AI", "CONN-AGENT-01", "ชุดตัวอย่างนโยบาย AI", "agency", "policy"),
                ("SRC-LAW-01", "CONN-AGENT-01", "ชุดตัวอย่างกฎหมาย", "law", "laws"),
            ):
                cur.execute(
                    """
                    INSERT INTO source_configs (
                        source_id, conn_id, name, type, bucket, provider,
                        schedule_cron, keyword_set_id, policy_id, retention,
                        status, approved_by, approved_at
                    )
                    VALUES (%s, %s, %s, %s, %s, 'internal', NULL, 'KW-01', 'POL-01', '365d', 'active', 'admin@betimes.local', NOW())
                    ON CONFLICT (source_id) DO UPDATE SET
                        conn_id = EXCLUDED.conn_id,
                        name = EXCLUDED.name,
                        type = EXCLUDED.type,
                        bucket = EXCLUDED.bucket,
                        status = 'active',
                        approved_by = 'admin@betimes.local',
                        approved_at = NOW()
                    """,
                    demo_source,
                )

            cur.execute(
                """
                INSERT INTO pipeline_settings (key, value, updated_by)
                VALUES (
                    'thresholds',
                    %s,
                    'system'
                )
                ON CONFLICT (key) DO NOTHING
                """,
                (Jsonb({"relevance_threshold": 0.35, "similarity_threshold_pct": 65.0, "auto_qa_sample_rate": 0.25}),),
            )

            base_classes = [
                {"name": "Entity", "desc": "กฎหมาย มาตรา หน่วยงาน ระบบ"},
                {"name": "Actor", "desc": "ดศ. สกมช. ผู้ให้บริการ หน่วยงาน"},
                {"name": "Context", "desc": "วันบังคับใช้ งบประมาณ เหตุการณ์"},
                {"name": "Property", "desc": "วงเงิน ระยะเวลา ระดับความเสี่ยง"},
                {"name": "Connection", "desc": "แก้ไข บังคับใช้กับ รับผิดชอบ"},
            ]
            domain_classes = [
                {"layer": "1. Market & Regulation", "classes": ["Law", "Section", "Standard", "Threat", "Policy"]},
                {"layer": "2. Client & Demand", "classes": ["Agency", "Process", "PainPoint", "Need", "Project", "BudgetCycle"]},
                {"layer": "3. Betimes Company", "classes": ["BusinessLine", "Solution", "Capability", "Partner", "DeliveredSystem"]},
            ]
            relations = [
                "REQUIRES",
                "PERFORMS",
                "REPORTS",
                "MAY_ADDRESS",
                "AMENDS",
                "RESPONSIBLE_FOR",
                "CITES",
            ]
            cur.execute(
                """
                INSERT INTO ontology_versions (
                    version_id, name, status, base_classes, domain_classes, relations, json_schema, created_by
                )
                VALUES (%s, %s, 'active', %s, %s, %s, %s, 'admin@betimes.local')
                ON CONFLICT (version_id) DO NOTHING
                """,
                (
                    "v2.1-si-1.0",
                    "Unified Base v2.1 + SI 3-Layer Ontology v1.0",
                    Jsonb(base_classes),
                    Jsonb(domain_classes),
                    Jsonb(relations),
                    Jsonb({"$schema": "https://json-schema.org/draft/2020-12/schema", "version": "v2.1-si-1.0"}),
                ),
            )

            kw_seed = [
                ("KW-001", "Cybercrime", "news", 1.2, [("SYN-001", "อาชญากรรมไซเบอร์", "th")]),
                ("KW-002", "Scammer", "news", 1.1, [("SYN-002", "มิจฉาชีพออนไลน์", "th")]),
                ("KW-003", "พนันออนไลน์", "news", 1.0, [("SYN-003", "online gambling", "en")]),
                ("KW-004", "Deepfake", "policy", 1.4, [("SYN-004", "ปลอมภาพ", "th"), ("SYN-005", "AI ปลอม", "th")]),
                ("KW-005", "AI Governance", "policy", 1.3, [("SYN-006", "ธรรมาภิบาล AI", "th")]),
                ("KW-006", "PDPA", "laws", 1.2, [("SYN-007", "พ.ร.บ.คุ้มครองข้อมูลส่วนบุคคล", "th")]),
                ("KW-007", "สกมช.", "agency", 1.3, [("SYN-008", "NCSA", "en")]),
                ("KW-008", "ทบทวนระบบ AI", "policy", 1.2, [("SYN-009", "AI Gateway", "en"), ("SYN-010", "ชุดหลักฐาน", "th")]),
            ]
            for kw_id, term, bucket, weight, syns in kw_seed:
                cur.execute(
                    """
                    INSERT INTO keywords (keyword_id, keyword_set_id, term, bucket, weight, status, created_by)
                    VALUES (%s, 'KW-01', %s, %s, %s, 'approved', 'admin@betimes.local')
                    ON CONFLICT (keyword_set_id, term) DO NOTHING
                    """,
                    (kw_id, term, bucket, weight),
                )
                for syn_id, syn_term, lang in syns:
                    cur.execute(
                        """
                        INSERT INTO synonyms (synonym_id, keyword_id, term, lang, status, proposed_by, approved_by)
                        VALUES (%s, %s, %s, %s, 'approved', 'system', 'admin@betimes.local')
                        ON CONFLICT (keyword_id, term) DO NOTHING
                        """,
                        (syn_id, kw_id, syn_term, lang),
                    )

            _seed_internal_base(cur)
        conn.commit()
    _project_internal_neo4j()
    logger.info("Seeded demo accounts, connections, sources, ontology, keywords, and 8 internal DB baselines.")
