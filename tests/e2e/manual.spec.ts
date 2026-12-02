import { expect, test, Locator, Page } from "@playwright/test";
import { execFileSync } from "child_process";
import fs from "fs";
import path from "path";

/**
 * User-manual walkthrough. Drives the REAL console against the REAL running stack (no mocks) the way a person would,
 * and captures numbered, annotated screenshots plus a manifest (title / caption / steps) that
 * `scripts/build_manual.py` turns into docs/USER_MANUAL.md.
 *
 * Output: $MANUAL_OUT/images/NN-slug.png and $MANUAL_OUT/manifest.json
 */
const OUT = process.env.MANUAL_OUT || "/e2e/manual-out";
const IMAGES = path.join(OUT, "images");
const API = process.env.API_URL || "http://api:8000";
const ADMIN_PW = process.env.DEMO_ADMIN_PASSWORD || "";
const TAG = new Date().toISOString().replace(/\D/g, "").slice(4, 14); // MMDDHHMMSS, unique per run
const CORPUS_DIR = `/tmp/manual_${TAG}`;

type Scene = { file: string; section: string; title: string; caption: string; steps: string[]; marks: number };
type SnapOpts = { marks?: Locator[]; full?: boolean };
type ManifestItem = { file: string; kind: string; expect: string; bucket: string; note: string };

const scenes: Scene[] = [];
let counter = 0;
let corpus: ManifestItem[] = [];

test.describe.configure({ mode: "serial" });
test.setTimeout(40 * 60 * 1000);

test.beforeAll(() => {
  fs.mkdirSync(IMAGES, { recursive: true });
  for (const f of fs.readdirSync(IMAGES)) if (f.endsWith(".png")) fs.rmSync(path.join(IMAGES, f)); // fresh set every run
  execFileSync("python3", ["/fixtures/generate_fresh_news.py", CORPUS_DIR], { env: { ...process.env, FRESH_TAG: TAG } });
  corpus = JSON.parse(fs.readFileSync(path.join(CORPUS_DIR, "manifest.json"), "utf-8")).files;
});

test.afterAll(() => {
  fs.writeFileSync(
    path.join(OUT, "manifest.json"),
    JSON.stringify({ generated: new Date().toISOString(), tag: TAG, scenes }, null, 2),
  );
});

// ---------------------------------------------------------------------------------------------- helpers
const settle = async (page: Page) => {
  await page.waitForLoadState("networkidle").catch(() => undefined);
  await page.evaluate(() => document.fonts.ready); // web fonts painted, so screenshots are stable
};

/** Red outline + numbered badge on each target (position:absolute so it also works for full-page shots). */
const highlight = async (marks: Locator[]) => {
  let n = 0;
  for (const loc of marks) {
    n += 1;
    const target = loc.first();
    if (!(await target.isVisible().catch(() => false))) continue;
    await target.evaluate((el, num) => {
      const e = el as HTMLElement;
      e.setAttribute("data-manual-outline", e.style.outline || "none");
      e.style.outline = "3px solid #e11d48";
      e.style.outlineOffset = "2px";
      const r = e.getBoundingClientRect();
      const badge = document.createElement("div");
      badge.className = "manual-badge";
      badge.textContent = String(num);
      badge.setAttribute(
        "style",
        `position:absolute;left:${Math.max(2, r.left + window.scrollX - 14)}px;top:${Math.max(2, r.top + window.scrollY - 14)}px;` +
          "z-index:2147483647;background:#e11d48;color:#fff;width:26px;height:26px;border-radius:9999px;" +
          "font:700 14px/26px sans-serif;text-align:center;box-shadow:0 1px 4px rgba(0,0,0,.45);pointer-events:none",
      );
      document.body.appendChild(badge);
    }, n);
  }
};

const clearHighlights = async (page: Page) => {
  await page.evaluate(() => {
    document.querySelectorAll(".manual-badge").forEach((b) => b.remove());
    document.querySelectorAll("[data-manual-outline]").forEach((node) => {
      const el = node as HTMLElement;
      const prev = el.getAttribute("data-manual-outline");
      el.style.outline = prev === "none" ? "" : (prev ?? "");
      el.style.outlineOffset = "";
      el.removeAttribute("data-manual-outline");
    });
  });
};

const snap = async (
  page: Page,
  section: string,
  slug: string,
  title: string,
  caption: string,
  steps: string[],
  opts: SnapOpts = {},
) => {
  counter += 1;
  const file = `${String(counter).padStart(2, "0")}-${slug}.png`;
  await settle(page);
  const marks = opts.marks ?? [];
  if (marks.length && !opts.full) await marks[0].first().scrollIntoViewIfNeeded().catch(() => undefined);
  await highlight(marks);
  await page.screenshot({ path: path.join(IMAGES, file), fullPage: !!opts.full, animations: "disabled" });
  await clearHighlights(page);
  scenes.push({ file, section, title, caption, steps, marks: marks.length });
};

const byId = (page: Page, id: string) => page.getByTestId(id);
const prefix = (page: Page, p: string) => page.locator(`[data-testid^='${p}']`);

const S = {
  login: "1. เข้าสู่ระบบ",
  home: "2. หน้าหลัก",
  guide: "3. เริ่มต้นเชื่อมข้อมูล",
  conn: "4. การเชื่อมต่อและแหล่งข้อมูล",
  upload: "5. ส่งเอกสารและข่าว",
  jobs: "6. สถานะงานและหลักฐานตรวจสอบ",
  kw: "7. คำสำคัญและเกณฑ์คะแนน",
  explore: "8. สำรวจข้อมูล โอกาส กราฟ และ Obsidian",
  libs: "9. ฐานข้อมูลภายใน 8 หมวด",
  roles: "10. บทบาทและสิทธิ์",
};

// ---------------------------------------------------------------------------------------------- the walkthrough
test("User manual walkthrough on the live stack", async ({ page, request }) => {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));

  // ====================================================================== 1. login
  await test.step("login", async () => {
    await page.goto("/");
    await snap(page, S.login, "login-page", "หน้าเข้าสู่ระบบ",
      "เปิดเบราว์เซอร์ไปที่ที่อยู่ของ console จะพบหน้าเข้าสู่ระบบ ระบบมี 3 บทบาท คือ admin, user และ viewer",
      ["กรอกอีเมล (①) และรหัสผ่าน (②) แล้วกด เข้าสู่ระบบ (③)",
       "ในโหมดสาธิต กดปุ่มบัญชีทางด้านขวา (④) เพื่อเข้าด้วยบทบาทนั้นได้ทันที"],
      { marks: [page.locator("#login-email"), page.locator("#login-password"), byId(page, "login-submit-btn"), byId(page, "demo-accounts-list")] });

    await page.fill("#login-email", "admin@betimes.local");
    await page.fill("#login-password", "definitely-wrong");
    await byId(page, "login-submit-btn").click();
    const err = page.getByText(/ไม่ถูกต้อง|invalid|Invalid|incorrect/i).first();
    await expect(err).toBeVisible();
    await snap(page, S.login, "login-wrong-password", "รหัสผ่านไม่ถูกต้อง",
      "หากกรอกรหัสผ่านผิด ระบบจะแจ้งข้อผิดพลาดและไม่ให้เข้า ไม่มีการเปิดเผยว่าอีเมลหรือรหัสผ่านข้อใดผิด",
      ["อ่านข้อความแจ้งเตือน (①) แล้วกรอกรหัสผ่านใหม่"], { marks: [err] });

    if (ADMIN_PW) {
      await page.fill("#login-password", ADMIN_PW);
      await snap(page, S.login, "login-filled", "กรอกอีเมลและรหัสผ่านที่ถูกต้อง",
        "รหัสผ่านถูกซ่อนเป็นจุดเสมอ", ["กรอกรหัสผ่านที่ผู้ดูแลให้ (①) แล้วกดเข้าสู่ระบบ"], { marks: [page.locator("#login-password")] });
      await byId(page, "login-submit-btn").click();
    } else {
      await byId(page, "demo-login-admin").click();
    }
    await expect(byId(page, "current-user-role")).toContainText("admin");
    await expect(byId(page, "system-ready")).toBeVisible({ timeout: 30_000 });
    await snap(page, S.login, "logged-in-header", "แถบด้านบนหลังเข้าสู่ระบบ",
      "แถบด้านบนแสดงชื่อผู้ใช้และบทบาท ปุ่มสลับบทบาทสำหรับสาธิต และปุ่มออกจากระบบ",
      ["ชื่อผู้ใช้ (①) และบทบาท (②)", "สลับบทบาทเพื่อทดสอบสิทธิ์ (③)", "ออกจากระบบ (④)"],
      { marks: [byId(page, "current-user-name"), byId(page, "current-user-role"), byId(page, "switch-role-viewer"), byId(page, "logout-btn")] });
  });

  // ====================================================================== 2. home
  await test.step("home dashboard", async () => {
    await byId(page, "nav-home").click();
    await expect(byId(page, "dataflow-strip")).toBeVisible();
    await snap(page, S.home, "home-overview", "ภาพรวมหน้าหลัก",
      "หน้าหลักสรุปว่าข้อมูลเข้ามาทางช่องทางใด ผ่านขั้นตอนไหนไปแล้ว และมีโอกาสทางธุรกิจอะไรเกิดขึ้น",
      ["เมนูหลักทางซ้าย (①)", "แถบสถานะความพร้อมของระบบ (②)"],
      { marks: [byId(page, "nav-home"), byId(page, "system-ready")] });
    await snap(page, S.home, "home-dataflow", "แถบเส้นทางข้อมูล",
      "แถบนี้แสดงเส้นทางตั้งแต่ข้อมูลเข้าจนถึงโอกาสที่ทำได้ ใช้ดูภาพรวมว่าขั้นไหนมีงานค้าง",
      ["ดูแถบเส้นทางข้อมูล (①) ว่าแต่ละขั้นมีจำนวนเท่าใด"], { marks: [byId(page, "dataflow-strip")] });
    await snap(page, S.home, "home-channels", "การ์ดช่องทางนำเข้า A–D",
      "ช่องทาง A อัปโหลดไฟล์ B ตัวดึงอัตโนมัติ C ผู้ช่วย/MCP D เว็บโอเพนซอร์ส แต่ละช่องทางแสดงจำนวนที่รับแล้ว",
      ["การ์ดช่องทางทั้งสี่ (①) กดเพื่อไปยังหน้าที่เกี่ยวข้อง"], { marks: [byId(page, "channel-cards")] });
    await snap(page, S.home, "home-steps", "การ์ดขั้นตอน Step 1–7",
      "แต่ละการ์ดคือขั้นประมวลผล ตัวเลขคือจำนวนรายการที่ผ่านขั้นนั้นแล้ว",
      ["การ์ดขั้นตอน (①) และตัวเลขผลลัพธ์ในแต่ละขั้น"], { marks: [byId(page, "step-cards")], full: true });
    await snap(page, S.home, "home-counts", "ตัวเลขตามช่องทางและผู้ให้บริการ",
      "ใช้ตรวจว่าแต่ละช่องทางและผู้ให้บริการส่งข้อมูลมาเท่าไร",
      ["จำนวนตามช่องทาง (①)", "จำนวนตามผู้ให้บริการ (②)"],
      { marks: [byId(page, "channel-counts"), byId(page, "provider-counts")] });
    await snap(page, S.home, "home-today-opportunities", "โอกาสวันนี้",
      "สรุปโอกาสที่ระบบสร้างจากข่าวล่าสุด กดไปที่หน้าสำรวจเพื่อดูรายละเอียดและหลักฐาน",
      ["รายการโอกาสวันนี้ (①)"], { marks: [byId(page, "today-opportunities")] });
    await snap(page, S.home, "home-stores", "ตรวจความตรงกันของฐานข้อมูล 4 ฐาน",
      "แผงนี้ตรวจว่าข้อมูลใน PostgreSQL, MinIO, Neo4j และ Obsidian vault ตรงกันจริง",
      ["สถานะการตรวจ (①)", "รายการตรวจรายข้อ (②)"],
      { marks: [byId(page, "reconcile-status"), byId(page, "reconcile-checks")], full: true });
  });

  // ====================================================================== 3. guide
  await test.step("guide page", async () => {
    await byId(page, "nav-guide").click();
    await expect(byId(page, "guide-page")).toBeVisible();
    await snap(page, S.guide, "guide-overview", "หน้าเริ่มต้นเชื่อมข้อมูล",
      "หน้านี้พาเชื่อมข้อมูลทีละช่องทาง พร้อมสถานะบริการและขั้นตอนการทำงาน",
      ["ภาพรวมของหน้า (①)", "สถานะบริการ PostgreSQL / Redis / MinIO / Neo4j (②)"],
      { marks: [byId(page, "guide-overview"), byId(page, "guide-services")] });
    await snap(page, S.guide, "guide-steps", "ลำดับขั้นการทำงาน",
      "แสดงลำดับตั้งแต่รับข้อมูลจนถึงปลายทางทั้ง 4 ฐาน",
      ["ลำดับขั้น (①)"], { marks: [byId(page, "guide-steps-flow")] });
    await snap(page, S.guide, "guide-channels", "การ์ดแต่ละช่องทางและสถานะการเชื่อมต่อ",
      "แต่ละช่องทางบอกว่าเชื่อมต่อแล้วกี่ตัวและได้รับข้อมูลแล้วเท่าไร พร้อมคำสั่งตัวอย่างให้คัดลอก",
      ["การ์ดช่องทาง (①)", "สถานะการเชื่อมต่อ (②)", "จำนวนที่รับแล้ว (③)"],
      { marks: [prefix(page, "channel-card-"), prefix(page, "channel-status-"), prefix(page, "channel-received-")], full: true });

    await byId(page, "guide-send-agent").click();
    await expect(byId(page, "guide-notice")).toBeVisible({ timeout: 30_000 });
    await snap(page, S.guide, "guide-send-agent", "ส่งข่าวตัวอย่างทางช่องทาง C (REST)",
      "กดปุ่มส่งตัวอย่างเพื่อทดลองส่งข่าวจริงเข้าระบบทาง REST ระบบรับเข้าคิวและสร้างงานให้ติดตาม",
      ["กดปุ่มส่งตัวอย่าง (①)", "อ่านข้อความยืนยัน (②)", "ติดตามความคืบหน้าของงาน (③)"],
      { marks: [byId(page, "guide-send-agent"), byId(page, "guide-notice"), byId(page, "guide-jobs")] });
    await byId(page, "guide-send-webhook").click();
    await expect(byId(page, "guide-notice")).toContainText("ส่งแล้ว", { timeout: 15_000 });
    await snap(page, S.guide, "guide-send-webhook", "ส่งข่าวตัวอย่างทางช่องทาง D (webhook)",
      "ทดลองส่งผลเฝ้าระวังเว็บแบบ webhook เหมือนที่ผู้ให้บริการภายนอกจะส่ง",
      ["กดปุ่มส่ง webhook (①)", "งานใหม่ปรากฏในรายการ (②)"],
      { marks: [byId(page, "guide-send-webhook"), byId(page, "guide-jobs")] });
    // wait until at least one tracked job left the "running" state (the workers moved it to a final outcome)
    await expect(page.locator('[data-testid="job-tracker-text"]:not([data-verdict="running"])').first()).toBeVisible({ timeout: 240_000 });
    await snap(page, S.guide, "guide-job-progress", "งานเดินผ่านขั้นตอนจนเสร็จ",
      "รอสักครู่ งานจะเดินผ่านขั้นตอนต่าง ๆ ทีละขั้น ตัวเลขของช่องทางเพิ่มขึ้นตามจริง",
      ["สถานะงานล่าสุด (①)"], { marks: [byId(page, "guide-jobs")] });
    await snap(page, S.guide, "guide-contract", "รูปแบบข้อมูลมาตรฐานที่ทุกช่องทางส่งเข้าระบบ",
      "ทุกช่องทางถูกแปลงเป็นรูปแบบเดียวกัน ข้อมูลซ้ำจะถูกตรวจจาก content_hash และไม่สร้างซ้ำ",
      ["รูปแบบข้อมูล (①)"], { marks: [byId(page, "guide-contract")] });
    await snap(page, S.guide, "guide-troubleshooting", "แก้ปัญหาเบื้องต้น",
      "รวมสาเหตุที่พบบ่อยและวิธีแก้ เช่น คีย์ไม่ถูกต้อง หรือบริการยังไม่พร้อม",
      ["ตารางแก้ปัญหา (①)"], { marks: [byId(page, "guide-troubleshooting")] });
  });

  // ====================================================================== 4. connectors
  await test.step("connectors and sources", async () => {
    await byId(page, "nav-connectors").click();
    await expect(byId(page, "connections-list")).toBeVisible();
    await snap(page, S.conn, "connectors-list", "รายการการเชื่อมต่อ",
      "ตารางแสดงทุกช่องทางที่ตั้งไว้ พร้อมชนิด สถานะ และปลายทาง แท็บด้านบนสลับระหว่างการเชื่อมต่อ แหล่งที่เปิดใช้ ขอเพิ่มแหล่ง และส่งเอกสาร",
      ["แท็บของหน้า (①)", "ตารางการเชื่อมต่อ (②)"],
      { marks: [byId(page, "connector-tab-connections"), byId(page, "connections-list")] });
    const row = byId(page, "conn-CONN-AGENT-01");
    await expect(row).toBeVisible();
    await snap(page, S.conn, "connectors-row-actions", "ปุ่มจัดการของแต่ละการเชื่อมต่อ (admin)",
      "ผู้ดูแลทดสอบการเชื่อมต่อ เปิดใช้ หรือหมุนคีย์ได้ คีย์ใหม่จะแสดงครั้งเดียว",
      ["ปุ่มทดสอบ (①)", "ปุ่มเปิดใช้ (②)", "ปุ่มหมุนคีย์ (③)"],
      { marks: [row.getByRole("button", { name: "ทดสอบ" }), row.getByRole("button", { name: "เปิดใช้" }), row.getByRole("button", { name: "หมุนคีย์" })] });
    await row.getByRole("button", { name: "ทดสอบ" }).click();
    // the table only shows the status column (test results are stored server-side), so wait for the reload to settle
    await page.waitForLoadState("networkidle");
    await row.getByRole("button", { name: "เปิดใช้" }).click();
    await expect(row).toContainText("active", { timeout: 15_000 });
    await snap(page, S.conn, "connectors-tested", "หลังทดสอบและเปิดใช้การเชื่อมต่อ",
      "หลังกดทดสอบและเปิดใช้ สถานะของแถวจะเป็น active", ["แถวที่ทดสอบแล้ว (①)"], { marks: [row] });

    await byId(page, "connector-tab-sources").click();
    await expect(byId(page, "active-sources")).toBeVisible();
    await snap(page, S.conn, "sources-active", "แหล่งข่าวที่เปิดใช้งานอยู่",
      "แสดงแหล่งที่ระบบติดตามจริง แยกตามกลุ่ม เช่น ข่าวรัฐ ข่าว AI ข่าวความมั่นคงไซเบอร์ และกฎหมาย",
      ["แท็บกลุ่มแหล่งข่าว (①)", "รายชื่อแหล่งที่เปิดใช้ (②)"],
      { marks: [prefix(page, "source-tab-"), byId(page, "active-sources")] });
    const tabs = prefix(page, "source-tab-");
    if ((await tabs.count()) > 1) {
      await tabs.nth(1).click();
      await snap(page, S.conn, "sources-second-group", "สลับดูอีกกลุ่มแหล่งข่าว",
        "กดแท็บกลุ่มอื่นเพื่อดูรายชื่อเว็บที่ติดตามในกลุ่มนั้น", ["แท็บกลุ่มที่เลือก (①)"], { marks: [tabs.nth(1), byId(page, "active-sources")] });
    }
  });

  // ====================================================================== 5. upload / manual ingest
  await test.step("upload every format and paste text", async () => {
    await byId(page, "connector-tab-upload").click();
    await page.selectOption("#upload-doc-type", "news");
    await page.selectOption("#upload-bucket", "technology");
    await snap(page, S.upload, "upload-form", "แบบฟอร์มส่งเอกสาร",
      "เลือกชนิดเอกสารและหมวด แล้วเลือกไฟล์ได้หลายไฟล์พร้อมกัน รองรับ PDF, DOCX, HTML, Markdown, TXT, CSV, รูปภาพ และ ZIP",
      ["เลือกชนิดเอกสาร (①)", "เลือกหมวด (②)"], { marks: [page.locator("#upload-doc-type"), page.locator("#upload-bucket")] });

    const files = corpus.map((m) => path.join(CORPUS_DIR, m.file));
    await byId(page, "upload-file-input").setInputFiles(files);
    await expect(byId(page, "upload-status-list")).toBeVisible({ timeout: 30_000 });
    await snap(page, S.upload, "upload-processing", "ระบบกำลังประมวลผลไฟล์",
      "หลังเลือกไฟล์ ระบบเริ่มส่งและประมวลผลทันที แต่ละไฟล์แสดงสถานะของตัวเองแยกกัน",
      ["รายการไฟล์และสถานะ (①)"], { marks: [byId(page, "upload-status-list")] });

    const STATE: Record<string, RegExp> = { stored: /พร้อมใช้|จัดหมวดแล้ว/, duplicate: /มีอยู่แล้ว/, filtered: /พร้อมใช้|จัดหมวดแล้ว/, fail: /ไม่สำเร็จ/ };
    for (const m of corpus) {
      await expect(byId(page, `upload-item-${m.file}`).first(), `${m.file} (${m.expect})`).toContainText(STATE[m.expect], { timeout: 180_000 });
    }
    await snap(page, S.upload, "upload-all-done", "ผลการประมวลผลครบทุกรูปแบบ",
      "ไฟล์ปกติแสดงพร้อมใช้ ไฟล์ซ้ำแสดงว่ามีอยู่แล้วและไม่สร้างซ้ำ ไฟล์เสียแสดงว่าไม่สำเร็จพร้อมเหตุผล",
      ["ผลของแต่ละไฟล์ (①)"], { marks: [byId(page, "upload-status-list")], full: true });

    await page.getByText("ส่งข้อความหรือลิงก์เพิ่ม").click();
    await byId(page, "line-webhook-text").fill(`ฝากติดตาม Deepfake หลอกลวงโอนเงิน (${TAG}) สกมช. ออกประกาศใหม่`);
    await snap(page, S.upload, "upload-line-text", "ส่งข้อความจากกลุ่มข่าว (LINE)",
      "วางข้อความข่าวด่วนจากกลุ่มลงช่องนี้ ระบบจะรับเข้าเหมือนข่าวอื่น",
      ["ข้อความที่จะส่ง (①)", "ปุ่มส่ง (②)"], { marks: [byId(page, "line-webhook-text"), byId(page, "line-webhook-submit")] });
    await byId(page, "line-webhook-submit").click();
    await expect(page.getByText(/รับข้อความจากกลุ่มแล้ว/).first()).toBeVisible();

    await byId(page, "manual-ingest-title").fill(`ข่าวพิมพ์เอง ${TAG}`);
    await byId(page, "manual-ingest-body").fill(`ดศ. และ สกมช. ประกาศแผน AI Gateway และ SOC กลาง (${TAG}) งบ 120 ล้านบาท`);
    await snap(page, S.upload, "upload-manual-form", "วางข่าวหรือลิงก์ด้วยตนเอง",
      "กรอกหัวข้อและเนื้อหาข่าว หรือวางลิงก์ให้ระบบดึงเนื้อหา แล้วกดส่ง",
      ["หัวข้อข่าว (①)", "เนื้อหาข่าว (②)", "ปุ่มส่ง (③)"],
      { marks: [byId(page, "manual-ingest-title"), byId(page, "manual-ingest-body"), byId(page, "manual-ingest-submit")] });
    await byId(page, "manual-ingest-submit").click();
    await expect(byId(page, "manual-ingest-notice")).toBeVisible({ timeout: 30_000 });
    await snap(page, S.upload, "upload-manual-result", "ผลหลังส่งข่าวที่พิมพ์เอง",
      "ระบบแจ้งว่ารับเข้าแล้วและให้เลขงานไปติดตามต่อที่หน้าสถานะงาน", ["ข้อความยืนยัน (①)"], { marks: [byId(page, "manual-ingest-notice")] });
  });

  // ====================================================================== 5b. request a new source (user -> admin)
  await test.step("request a source as user, approve as admin", async () => {
    await byId(page, "switch-role-user").click();
    await expect(byId(page, "current-user-role")).toContainText("user");
    await byId(page, "nav-connectors").click();
    await byId(page, "connector-tab-catalog").click();
    await expect(byId(page, "non-admin-notice")).toBeVisible();
    await snap(page, S.conn, "catalog-user", "ขอเพิ่มแหล่งข่าว (บทบาท user)",
      "ผู้ใช้เลือกเว็บจากรายการแล้วกดขอติดตาม ผู้ดูแลเป็นผู้อนุมัติ",
      ["กลุ่มแหล่งข่าว", "ข้อความอธิบายสิทธิ์ (①)", "ปุ่มขอติดตามเว็บนี้ (②)"],
      { marks: [byId(page, "non-admin-notice"), byId(page, "submit-ticket-btn")] });
    const ticketPosted = page.waitForResponse((r) => r.url().endsWith("/v1/source-requests") && r.request().method() === "POST");
    await byId(page, "submit-ticket-btn").first().click();
    await ticketPosted;
    await expect(byId(page, "source-requests-list")).toContainText("รอเปิดใช้", { timeout: 15_000 });
    await snap(page, S.conn, "catalog-ticket-sent", "คำขอถูกส่งแล้ว",
      "คำขอปรากฏในรายการ สถานะ รอเปิดใช้", ["รายการคำขอ (①)"], { marks: [byId(page, "source-requests-list")] });
    await byId(page, "switch-role-admin").click();
    await expect(byId(page, "current-user-role")).toContainText("admin");
    await byId(page, "nav-connectors").click();
    await byId(page, "connector-tab-catalog").click();
    const approve = prefix(page, "approve-ticket-").first();
    await expect(approve).toBeVisible({ timeout: 15_000 });
    await snap(page, S.conn, "catalog-admin-approve", "ผู้ดูแลอนุมัติคำขอ",
      "ผู้ดูแลเห็นปุ่มเปิดใช้ข้างคำขอที่รออยู่", ["ปุ่มเปิดใช้ (①)"], { marks: [approve] });
    const decided = page.waitForResponse((r) => r.url().includes("/decision") && r.request().method() === "POST");
    await approve.click();
    await decided;
    await expect(byId(page, "source-requests-list")).toContainText("เปิดใช้แล้ว", { timeout: 15_000 });
    await snap(page, S.conn, "catalog-approved", "คำขอได้รับอนุมัติ",
      "สถานะเปลี่ยนเป็นเปิดใช้แล้ว และแหล่งใหม่ถูกเพิ่มในรายการแหล่งที่เปิดใช้", ["รายการคำขอ (①)"], { marks: [byId(page, "source-requests-list")] });
  });

  // ====================================================================== 6. jobs, records, audit
  await test.step("jobs, raw records, audit", async () => {
    await byId(page, "nav-jobs").click();
    await expect(byId(page, "tab-jobs")).toBeVisible();
    await snap(page, S.jobs, "jobs-list", "สถานะงานทั้งหมด",
      "ทุกการนำเข้าเป็นหนึ่งงาน แสดงช่องทาง ขั้นตอนที่ถึง สถานะ จำนวนเข้า-ออก และจำนวนที่ซ้ำ",
      ["แท็บสถานะงาน บันทึกดิบ และบันทึกการตรวจสอบ (①)"],
      { marks: [byId(page, "tab-jobs"), byId(page, "tab-records"), byId(page, "tab-audit")] });
    await byId(page, "tab-records").click();
    const record = prefix(page, "raw-record-").first();
    await expect(record).toBeVisible({ timeout: 30_000 });
    await snap(page, S.jobs, "records-list", "บันทึกดิบที่รับเข้า",
      "รายการเอกสารและข่าวที่รับเข้าแล้ว ทุกรายการเก็บต้นฉบับไว้ตรวจย้อนหลัง", ["แถวบันทึก (①)"], { marks: [record] });
    await record.click();
    await expect(byId(page, "record-detail-drawer")).toBeVisible();
    await snap(page, S.jobs, "record-drawer", "รายละเอียดบันทึกและหลักฐาน",
      "กดแถวเพื่อดูเนื้อหา แหล่งที่มา ผู้ส่ง เวลา และผลการจัดหมวด", ["แผงรายละเอียด (①)"], { marks: [byId(page, "record-detail-drawer")] });
    await page.keyboard.press("Escape");
    await byId(page, "tab-audit").click();
    await expect(byId(page, "export-audit-csv")).toBeVisible();
    await snap(page, S.jobs, "audit-log", "บันทึกการตรวจสอบ (Audit)",
      "ทุกการเปลี่ยนแปลงสำคัญบันทึกผู้ทำ บทบาท การกระทำ และสถานะก่อน-หลัง ส่งออกเป็น CSV หรือ JSON ได้",
      ["ปุ่มส่งออก CSV (①)", "ปุ่มส่งออก JSON (②)"], { marks: [byId(page, "export-audit-csv"), byId(page, "export-audit-json")] });
    const [dl] = await Promise.all([page.waitForEvent("download"), byId(page, "export-audit-csv").click()]);
    expect(dl.suggestedFilename()).toMatch(/audit/i);
  });

  // ====================================================================== 7. keywords
  await test.step("keywords, proposals, thresholds, rounds", async () => {
    const term = `โครงข่ายควอนตัม${TAG}`;
    const proposed = `ข้อเสนอจากเอเจนต์${TAG}`;
    await request.post(`${API}/v1/keywords/proposals`, {
      headers: { "X-N2B-Actor": "agent-mcp", "X-N2B-Role": "user" },
      data: { terms: [proposed], reason: "พบซ้ำในข่าวชุดใหม่" },
    });
    await byId(page, "nav-keywords").click();
    await expect(page.getByPlaceholder("คำสำคัญใหม่")).toBeVisible();
    await snap(page, S.kw, "keywords-overview", "หน้าคำสำคัญ",
      "คำสำคัญใช้คัดว่าข่าวใดเกี่ยวข้อง หน้านี้รวมเกณฑ์คะแนน ข้อเสนอจากผู้ช่วย รอบขยายคำพ้อง และทะเบียนคำสำคัญ",
      ["เกณฑ์คะแนน (①)", "ข้อเสนอรออนุมัติ (②)", "รอบขยายคำพ้อง (③)"],
      { marks: [page.locator("#rel-threshold"), byId(page, "keyword-proposals-list"), byId(page, "keyword-rounds")], full: true });

    await page.getByPlaceholder("คำสำคัญใหม่").fill(term);
    await page.getByPlaceholder("คำพ้องคั่นด้วย ,").fill(`quantumnet${TAG}, ควอนตัมเน็ต`);
    await snap(page, S.kw, "keywords-add-form", "เพิ่มคำสำคัญและคำพ้อง",
      "กรอกคำสำคัญใหม่ และคำพ้องคั่นด้วยเครื่องหมายจุลภาค แล้วกดเพิ่มคำสำคัญ",
      ["ช่องคำสำคัญ (①)", "ช่องคำพ้อง (②)"], { marks: [page.getByPlaceholder("คำสำคัญใหม่"), page.getByPlaceholder("คำพ้องคั่นด้วย ,")] });
    await page.getByRole("button", { name: /เพิ่มคำสำคัญ/ }).click();
    await expect(page.getByText(term).first()).toBeVisible();
    await snap(page, S.kw, "keywords-added", "คำสำคัญที่เพิ่มปรากฏในทะเบียน",
      "คำสำคัญและคำพ้องใหม่ปรากฏทันทีและถูกใช้กับข่าวชุดถัดไป", ["คำสำคัญใหม่ (①)"], { marks: [page.getByText(term).first()] });

    await byId(page, "nav-home").click();
    await byId(page, "nav-keywords").click();
    const proposal = page.locator("[data-testid^='proposal-']", { hasText: proposed });
    await expect(proposal).toBeVisible();
    await snap(page, S.kw, "keywords-proposal", "ข้อเสนอคำสำคัญจากผู้ช่วย (agent)",
      "ผู้ช่วยหรือ MCP เสนอคำใหม่ได้ แต่คำจะไม่ถูกใช้จนกว่าผู้ดูแลอนุมัติ", ["ข้อเสนอที่รออนุมัติ (①)", "ปุ่มอนุมัติ (②)"],
      { marks: [proposal, proposal.locator("[data-testid^='approve-proposal-']")] });
    await proposal.locator("[data-testid^='approve-proposal-']").click();
    await expect(page.getByText(proposed).first()).toBeVisible();

    await page.locator("#rel-threshold").fill("0.4");
    await snap(page, S.kw, "keywords-thresholds", "ปรับเกณฑ์คะแนนความเกี่ยวข้อง",
      "ปรับเกณฑ์ความเกี่ยวข้องและเกณฑ์ความคล้าย แล้วกดบันทึก หรือบันทึกพร้อมประมวลผลใหม่",
      ["ช่องเกณฑ์ความเกี่ยวข้อง (①)", "ปุ่มบันทึก (②)", "ปุ่มบันทึกและประมวลผลใหม่ (③)"],
      { marks: [page.locator("#rel-threshold"), byId(page, "save-thresholds-btn"), byId(page, "save-and-reprocess-btn")] });
    await byId(page, "save-thresholds-btn").click();
    await expect(page.getByText(/บันทึกเกณฑ์คะแนน/)).toBeVisible();
    await page.locator("#rel-threshold").fill("0.35");
    await byId(page, "save-thresholds-btn").click();

    await byId(page, "run-round-expand").click();
    await expect(page.getByText(/สั่งรอบขยายคำพ้อง/)).toBeVisible();
    await byId(page, "run-round-organize").click();
    await expect(page.getByText(/สั่งรอบจัดระเบียบ/)).toBeVisible();
    await snap(page, S.kw, "keywords-rounds-started", "สั่งรอบขยายคำพ้องและจัดระเบียบ",
      "สั่งให้ระบบเสนอคำพ้องใหม่และจัดกลุ่มคำที่ใกล้กัน งานรันเบื้องหลัง", ["ปุ่มรอบขยายคำพ้อง (①)", "ปุ่มรอบจัดระเบียบ (②)"],
      { marks: [byId(page, "run-round-expand"), byId(page, "run-round-organize")] });
    await expect
      .poll(async () => {
        await byId(page, "refresh-rounds").click();
        return await byId(page, "keyword-rounds").innerText();
      }, { timeout: 240_000, intervals: [5_000] })
      .toMatch(/\d{4}-\d{2}-\d{2}T/);
    await snap(page, S.kw, "keywords-rounds-done", "ผลของรอบขยายคำพ้องและจัดระเบียบ",
      "เมื่อรอบเสร็จ จะมีคำพ้องรอตรวจ กลุ่มคำ และคำผู้สมัครให้ผู้ดูแลพิจารณา",
      ["เวลารอบล่าสุด (①)", "คำผู้สมัคร (②)", "กลุ่มคำ (③)"],
      { marks: [byId(page, "last-rounds"), byId(page, "keyword-candidates-list"), byId(page, "keyword-clusters-list")], full: true });
    const approveSyn = prefix(page, "approve-synonym-").first();
    if (await approveSyn.isVisible().catch(() => false)) {
      await snap(page, S.kw, "keywords-synonym-review", "ตรวจและอนุมัติคำพ้องที่ระบบเสนอ",
        "ผู้ดูแลอนุมัติคำพ้องที่เห็นว่าถูกต้อง คำที่ยังไม่อนุมัติจะไม่ถูกนำไปใช้", ["ปุ่มอนุมัติคำพ้อง (①)"],
        { marks: [approveSyn] });
      await approveSyn.click();
    }
  });

  // ====================================================================== 8. explore
  await test.step("explore opportunities, evidence, graph, vault", async () => {
    await byId(page, "nav-explore").click();
    await byId(page, "explore-tab-signals").click();
    await expect(prefix(page, "opportunity-").first()).toBeVisible({ timeout: 60_000 });
    await snap(page, S.explore, "explore-opportunities", "โอกาสที่ระบบสร้างจากข่าว",
      "แต่ละการ์ดคือโอกาส บอกว่าเกิดอะไรขึ้น ใครเกี่ยวข้อง ทำไมตอนนี้ และบริษัทเหมาะกับอะไร พร้อมหลักฐานอ้างอิง",
      ["แท็บโอกาส (①)", "การ์ดโอกาสแรก (②)"],
      { marks: [byId(page, "explore-tab-signals"), prefix(page, "opportunity-").first()] });
    await snap(page, S.explore, "explore-opportunities-full", "รายการโอกาสทั้งหมด",
      "เลื่อนดูโอกาสทั้งหมด จัดเรียงตามความเร่งด่วนและเวลาอัปเดต", ["รายการโอกาส (①)"],
      { marks: [byId(page, "opportunity-list")], full: true });

    await byId(page, "explore-tab-graph").click();
    await page.getByText("รายละเอียดการตรวจเพิ่มเติม").click();
    await byId(page, "knowledge-search-input").fill("Deepfake สกมช. ศูนย์รับมือ");
    await snap(page, S.explore, "explore-search-form", "ค้นหลักฐานแบบผสม (ข้อความ + ความหมาย)",
      "พิมพ์คำค้น ระบบค้นทั้งจากคำและความหมายแล้วจัดอันดับด้วยคะแนน", ["ช่องค้นหา (①)", "ปุ่มค้นหา (②)"],
      { marks: [byId(page, "knowledge-search-input"), byId(page, "knowledge-search-btn")] });
    await byId(page, "knowledge-search-btn").click();
    await expect(byId(page, "knowledge-search-results")).toContainText("Chunks", { timeout: 90_000 });
    await snap(page, S.explore, "explore-search-results", "ผลการค้นหาพร้อมคะแนนและแหล่งอ้างอิง",
      "ผลลัพธ์แสดงชิ้นข้อความที่เกี่ยวข้อง คะแนน และแหล่งที่มาของแต่ละชิ้น ใช้ตรวจว่าคำตอบอ้างอิงได้จริง",
      ["ผลการค้นหา (①)"], { marks: [byId(page, "knowledge-search-results")], full: true });

    await byId(page, "tab-step4-graph").click();
    await expect(page.getByText(/Typed Edges/)).toBeVisible();
    await snap(page, S.explore, "explore-graph", "กราฟความสัมพันธ์ (Neo4j)",
      "แสดงโหนด (หน่วยงาน ขีดความสามารถ โครงการ พาร์ตเนอร์) และความสัมพันธ์ที่มีรหัสหลักฐานกำกับ",
      ["แท็บกราฟ (①)", "ตารางความสัมพันธ์ (②)"], { marks: [byId(page, "tab-step4-graph"), page.getByText(/Typed Edges/)], full: true });
    await byId(page, "tab-step6-signals").click();
    await expect(byId(page, "signals-list")).toBeVisible();
    await snap(page, S.explore, "explore-signals", "สัญญาณที่ตรวจพบ",
      "สัญญาณคือเหตุการณ์สำคัญที่ระบบพบในข่าว เช่น กฎหมายใหม่หรืองบประมาณ ก่อนแปลงเป็นโอกาส", ["รายการสัญญาณ (①)"],
      { marks: [byId(page, "signals-list")] });
    await byId(page, "tab-step5-delta").click();
    await snap(page, S.explore, "explore-delta", "เทียบกฎหมายและมาตรฐาน (Regulatory Delta) และนำเข้า Ontology",
      "เทียบข้อความใหม่กับกฎหมายหรือมาตรฐานเดิมว่ามีอะไรเปลี่ยน และนำเข้ากรอบ Ontology 3 ชั้น",
      ["แท็บเทียบกฎหมาย (①)"], { marks: [byId(page, "tab-step5-delta")], full: true });
    await byId(page, "tab-obsidian-vault").click();
    await expect(page.getByText(/Evidence Quotes/).first()).toBeVisible();
    await snap(page, S.explore, "explore-obsidian", "บันทึกใน Obsidian vault",
      "ทุกโอกาสมีบันทึก Markdown พร้อมคำพูดหลักฐาน เปิดอ่านต่อใน Obsidian ได้",
      ["แท็บ Obsidian (①)", "หัวข้อหลักฐาน (②)"], { marks: [byId(page, "tab-obsidian-vault"), page.getByText(/Evidence Quotes/).first()], full: true });
  });

  // ====================================================================== 9. internal libraries
  await test.step("internal libraries", async () => {
    await byId(page, "nav-explore").click();
    await byId(page, "explore-tab-knowledge").click();
    const libs: Array<[string, string]> = [
      ["laws", "กฎหมาย"], ["standards", "มาตรฐาน"], ["presales", "งานก่อนขาย"], ["postsales", "งานหลังขาย"],
      ["partners", "พาร์ตเนอร์"], ["capability", "ขีดความสามารถ"], ["agency", "หน่วยงาน"], ["domain", "โดเมน"],
    ];
    await snap(page, S.libs, "libs-overview", "ฐานข้อมูลภายในทั้ง 8 หมวด",
      "บริษัทเก็บความรู้ภายในแยก 8 หมวด ระบบใช้ข้อมูลเหล่านี้จับคู่กับข่าวเพื่อหาโอกาส",
      ["ปุ่มเลือกหมวด (①)", "รายการบันทึกในหมวดที่เลือก (②)"],
      { marks: [byId(page, "internal-lib-laws"), byId(page, "internal-records-list")] });
    for (const [lib, label] of libs) {
      const loaded = page.waitForResponse((r) => r.url().endsWith(`/v1/internal/${lib}`) && r.request().method() === "GET");
      await byId(page, `internal-lib-${lib}`).click();
      await loaded;
      await expect(byId(page, "internal-records-list")).toBeVisible();
      await snap(page, S.libs, `lib-${lib}`, `หมวด${label}`,
        `รายการบันทึกในหมวด${label} ที่ระบบเตรียมไว้เป็นฐานตั้งต้น และที่ผู้ใช้เพิ่มเอง`, ["หมวดที่เลือก (①)", "รายการบันทึก (②)"],
        { marks: [byId(page, `internal-lib-${lib}`), byId(page, "internal-records-list")] });
    }
    await byId(page, "internal-lib-presales").click();
    const title = `ข้อเสนอผู้ใช้ ${TAG}`;
    await byId(page, "internal-title-input").fill(title);
    await byId(page, "internal-content-input").fill(`รายละเอียดข้อเสนอ ZXQ${TAG} ระบบเฝ้าระวังภัยไซเบอร์ สกมช.`);
    await snap(page, S.libs, "libs-add-form", "เพิ่มบันทึกใหม่ในหมวด",
      "กรอกชื่อและรายละเอียด หรือเลือกไฟล์ แล้วกดบันทึก ระบบเก็บทั้งต้นฉบับและทำดัชนีค้นหา",
      ["ช่องชื่อ (①)", "ช่องรายละเอียด (②)", "ปุ่มบันทึก (③)"],
      { marks: [byId(page, "internal-title-input"), byId(page, "internal-content-input"), byId(page, "internal-upload-btn")] });
    await byId(page, "internal-upload-btn").click();
    await expect(byId(page, "internal-records-list")).toContainText(title);
    await snap(page, S.libs, "libs-added", "บันทึกที่เพิ่มปรากฏในรายการ",
      "บันทึกใหม่ปรากฏทันทีและค้นเจอผ่านการค้นหาหลักฐาน", ["บันทึกใหม่ (①)"], { marks: [page.getByText(title).first()] });
  });

  // ====================================================================== 10. roles
  await test.step("role permissions", async () => {
    await byId(page, "switch-role-viewer").click();
    await expect(byId(page, "current-user-role")).toContainText("viewer");
    await byId(page, "nav-keywords").click();
    const addKw = page.getByRole("button", { name: /เพิ่มคำสำคัญ/ });
    await expect(addKw).toBeDisabled();
    await snap(page, S.roles, "role-viewer-keywords", "viewer ดูได้อย่างเดียว",
      "บทบาท viewer อ่านข้อมูลได้ แต่ปุ่มที่เปลี่ยนข้อมูลจะถูกปิด", ["ปุ่มที่ถูกปิดสำหรับ viewer (①)", "บทบาทปัจจุบัน (②)"],
      { marks: [addKw, byId(page, "current-user-role")] });
    await byId(page, "nav-connectors").click();
    await byId(page, "connector-tab-upload").click();
    await page.getByText("ส่งข้อความหรือลิงก์เพิ่ม").click();
    await expect(byId(page, "manual-ingest-submit")).toBeDisabled();
    await snap(page, S.roles, "role-viewer-upload", "viewer ส่งข่าวไม่ได้",
      "viewer ส่งเอกสารหรือข้อความเข้าระบบไม่ได้", ["ปุ่มส่งที่ถูกปิด (①)"], { marks: [byId(page, "manual-ingest-submit")] });
    await byId(page, "switch-role-user").click();
    await expect(byId(page, "current-user-role")).toContainText("user");
    await byId(page, "nav-keywords").click();
    await expect(page.getByRole("button", { name: /เพิ่มคำสำคัญ/ })).toBeEnabled();
    await snap(page, S.roles, "role-user-keywords", "user เพิ่มและเสนอข้อมูลได้",
      "บทบาท user เพิ่มข้อมูลและส่งคำขอได้ แต่การอนุมัติและจัดการการเชื่อมต่อเป็นสิทธิ์ของ admin",
      ["ปุ่มเพิ่มคำสำคัญใช้งานได้ (①)"], { marks: [page.getByRole("button", { name: /เพิ่มคำสำคัญ/ })] });
    await byId(page, "nav-connectors").click();
    await expect(byId(page, "conn-CONN-AGENT-01")).toBeVisible();
    await snap(page, S.roles, "role-user-connectors", "user ไม่เห็นปุ่มจัดการการเชื่อมต่อ",
      "ปุ่มทดสอบ เปิดใช้ และหมุนคีย์แสดงเฉพาะ admin", ["แถวที่ไม่มีปุ่มจัดการ (①)"], { marks: [byId(page, "conn-CONN-AGENT-01")] });
    await byId(page, "switch-role-admin").click();
    await expect(byId(page, "current-user-role")).toContainText("admin");
    await byId(page, "nav-home").click();
    await snap(page, S.roles, "role-admin-home", "admin กลับมาเห็นสิทธิ์ครบ",
      "admin จัดการได้ทุกอย่าง รวมถึงอนุมัติแหล่งข่าวและคำสำคัญ", ["บทบาท admin (①)"], { marks: [byId(page, "current-user-role")] });
  });

  await test.step("logout", async () => {
    await byId(page, "logout-btn").click();
    await expect(byId(page, "demo-login-admin")).toBeVisible();
    await snap(page, S.login, "logged-out", "ออกจากระบบ",
      "กดออกเมื่อใช้งานเสร็จ เซสชันจะถูกล้างและกลับมาหน้าเข้าสู่ระบบ", ["หน้าเข้าสู่ระบบหลังออก (①)"], { marks: [byId(page, "demo-accounts-list")] });
  });

  expect(errors).toEqual([]);
  expect(scenes.length).toBeGreaterThanOrEqual(60);
});
