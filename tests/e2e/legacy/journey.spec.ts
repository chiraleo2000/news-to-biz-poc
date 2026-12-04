import { expect, test, Page } from "@playwright/test";
import { execFileSync } from "child_process";
import fs from "fs";
import path from "path";

/**
 * Real-user journey on a BRAND-NEW news batch (unique tag per run, never ingested before).
 * One serial scenario: login -> upload every format -> watch jobs -> keywords & rounds -> connectors ->
 * explore (hybrid search / graph / signals / vault / opportunities) -> internal DBs -> viewer restrictions -> logout.
 */
const SHOTS = process.env.JOURNEY_SHOTS || "/e2e/screenshots/journey";
const TAG = new Date().toISOString().replace(/\D/g, "").slice(4, 14); // MMDDHHMMSS
const CORPUS_DIR = `/tmp/fresh_${TAG}`;
const API = process.env.API_URL || "http://api:8000";
const ADMIN_PW = process.env.DEMO_ADMIN_PASSWORD || "";

type ManifestItem = { file: string; kind: string; expect: string; bucket: string; note: string };

test.describe.configure({ mode: "serial" });
test.setTimeout(35 * 60 * 1000);

let manifest: ManifestItem[] = [];
let n = 0;
const shot = async (page: Page, name: string) => {
  n += 1;
  await page.screenshot({ path: path.join(SHOTS, `${String(n).padStart(2, "0")}-${name}.png`), fullPage: true });
};

test.beforeAll(() => {
  fs.mkdirSync(SHOTS, { recursive: true });
  execFileSync("python3", ["/fixtures/generate_fresh_news.py", CORPUS_DIR], { env: { ...process.env, FRESH_TAG: TAG } });
  manifest = JSON.parse(fs.readFileSync(path.join(CORPUS_DIR, "manifest.json"), "utf-8")).files;
});

const STATE_TEXT: Record<string, RegExp> = {
  stored: /พร้อมใช้|จัดหมวดแล้ว/,
  duplicate: /มีอยู่แล้ว/,
  filtered: /พร้อมใช้|จัดหมวดแล้ว/,
  fail: /ไม่สำเร็จ/,
};

test("Full user journey on fresh news data", async ({ page, request }) => {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));

  // ------------------------------------------------------------------ 1. login (wrong password, real password, demo)
  await test.step("login: wrong password rejected, real password accepted", async () => {
    await page.goto("/");
    await shot(page, "login");
    await page.fill("#login-email", "admin@betimes.local");
    await page.fill("#login-password", "definitely-wrong");
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByText(/ไม่ถูกต้อง|invalid|Invalid|incorrect/i).first()).toBeVisible();
    await shot(page, "login-wrong-password");
    if (ADMIN_PW) {
      await page.fill("#login-password", ADMIN_PW);
      await page.getByTestId("login-submit-btn").click();
      await expect(page.getByTestId("current-user-role")).toContainText("admin");
      await page.getByTestId("logout-btn").click();
    }
    await page.getByTestId("demo-login-admin").click();
    await expect(page.getByTestId("current-user-role")).toContainText("admin");
  });

  await test.step("home dashboard shows the dataflow and system state", async () => {
    await expect(page.getByTestId("system-ready")).toContainText("พร้อม");
    await expect(page.getByTestId("dataflow-strip")).toContainText("นำเข้า Ontology");
    await expect(page.getByTestId("channel-counts")).toBeVisible();
    await shot(page, "home-before");
  });

  // ------------------------------------------------------------------ 2. upload every format
  await test.step("upload the whole fresh corpus (pdf/docx/html/md/txt/csv/png/zip/duplicate/corrupt)", async () => {
    await page.getByTestId("nav-connectors").click();
    await page.getByTestId("connector-tab-upload").click();
    await page.selectOption("#upload-doc-type", "news");
    await page.selectOption("#upload-bucket", "technology");
    const files = manifest.map((m) => path.join(CORPUS_DIR, m.file));
    await page.getByTestId("upload-file-input").setInputFiles(files);
    for (const m of manifest) {
      const row = page.getByTestId(`upload-item-${m.file}`).first();
      await expect(row, `${m.file} (${m.expect})`).toContainText(STATE_TEXT[m.expect], { timeout: 120_000 });
    }
    await shot(page, "upload-all-formats");
  });

  await test.step("paste LINE text and a manual news item", async () => {
    await page.getByText("ส่งข้อความหรือลิงก์เพิ่ม").click();
    await page.getByTestId("line-webhook-text").fill(`ฝากติดตาม Deepfake หลอกลวงโอนเงิน (${TAG}) สกมช. ออกประกาศใหม่`);
    await page.getByTestId("line-webhook-submit").click();
    await expect(page.getByText(/รับข้อความจากกลุ่มแล้ว/).first()).toBeVisible();
    await page.getByTestId("manual-ingest-title").fill(`ข่าวพิมพ์เอง ${TAG}`);
    await page.getByTestId("manual-ingest-body").fill(`ดศ. และ สกมช. ประกาศแผน AI Gateway และ SOC กลาง (${TAG}) งบ 120 ล้านบาท`);
    await page.getByTestId("manual-ingest-submit").click();
    await expect(page.getByTestId("manual-ingest-notice")).toBeVisible({ timeout: 30_000 });
    await shot(page, "manual-and-line-ingest");
  });

  // ------------------------------------------------------------------ 3. jobs / records / audit
  await test.step("jobs, raw records drawer and audit export", async () => {
    await page.getByTestId("nav-jobs").click();
    await expect(page.getByTestId("tab-jobs")).toBeVisible();
    await shot(page, "jobs");
    await page.getByTestId("tab-records").click();
    const record = page.locator("[data-testid^='raw-record-']").first();
    await expect(record).toBeVisible({ timeout: 30_000 });
    await record.click();
    await expect(page.getByTestId("record-detail-drawer")).toBeVisible();
    await shot(page, "record-drawer");
    await page.getByTestId("tab-audit").click();
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("export-audit-csv").click()]);
    expect(dl.suggestedFilename()).toMatch(/audit/i);
    await shot(page, "audit-export");
  });

  // ------------------------------------------------------------------ 4. keywords, thresholds, rounds
  await test.step("keywords: add term+synonym, approve an agent proposal, tune thresholds, run rounds", async () => {
    const term = `โครงข่ายควอนตัม${TAG}`;
    await request.post(`${API}/v1/keywords/proposals`, {
      headers: { "X-N2B-Actor": "agent-mcp", "X-N2B-Role": "user" },
      data: { terms: [`ข้อเสนอจากเอเจนต์${TAG}`], reason: "พบซ้ำในข่าวชุดใหม่" },
    });
    await page.getByTestId("nav-keywords").click();
    await page.getByPlaceholder("คำสำคัญใหม่").fill(term);
    await page.getByPlaceholder("คำพ้องคั่นด้วย ,").fill(`quantumnet${TAG}, ควอนตัมเน็ต`);
    await page.getByRole("button", { name: /เพิ่มคำสำคัญ/ }).click();
    await expect(page.getByText(term).first()).toBeVisible();
    await expect(page.getByText(`quantumnet${TAG}`).first()).toBeVisible();

    await page.getByTestId("nav-home").click();
    await page.getByTestId("nav-keywords").click();
    const proposal = page.locator("[data-testid^='proposal-']", { hasText: `ข้อเสนอจากเอเจนต์${TAG}` });
    await expect(proposal).toBeVisible();
    await proposal.locator("[data-testid^='approve-proposal-']").click();
    await expect(page.getByText(`ข้อเสนอจากเอเจนต์${TAG}`).first()).toBeVisible();

    await page.locator("#rel-threshold").fill("0.4");
    await page.getByTestId("save-thresholds-btn").click();
    await expect(page.getByText(/บันทึกเกณฑ์คะแนน/)).toBeVisible();
    await page.locator("#rel-threshold").fill("0.35");
    await page.getByTestId("save-thresholds-btn").click();

    await page.getByTestId("run-round-expand").click();
    await expect(page.getByText(/สั่งรอบขยายคำพ้อง/)).toBeVisible();
    await page.getByTestId("run-round-organize").click();
    await expect(page.getByText(/สั่งรอบจัดระเบียบ/)).toBeVisible();
    await expect(page.getByTestId("keyword-candidates-list")).toBeVisible();
    await expect(page.getByTestId("keyword-clusters-list")).toBeVisible();
    await shot(page, "keywords-rounds");
    // the worker finishes both rounds in the background; refresh and look at the review queue
    await expect
      .poll(async () => {
        await page.getByTestId("refresh-rounds").click();
        return await page.getByTestId("keyword-rounds").innerText();
      }, { timeout: 240_000, intervals: [5_000] })
      .toMatch(/\d{4}-\d{2}-\d{2}T/);
    const approveSyn = page.locator("[data-testid^='approve-synonym-']").first();
    if (await approveSyn.isVisible().catch(() => false)) await approveSyn.click();
    await shot(page, "keywords-rounds-done");
  });

  // ------------------------------------------------------------------ 5. connectors
  await test.step("connectors: test, activate, rotate key, run collector, source tickets", async () => {
    // rotate a throwaway connection: rotating the seeded CONN-AGENT-01 would invalidate the documented dev key for every later run
    const spare = `CONN-UI-${TAG}`;
    const made = await request.post(`${API}/v1/connections`, {
      headers: { "X-N2B-Actor": "journey-admin", "X-N2B-Role": "admin" },
      data: { conn_id: spare, name: `ui journey ${TAG}`, type: "agent", provider: "internal" },
    });
    expect(made.status()).toBe(201);
    await page.getByTestId("nav-connectors").click();
    const row = page.getByTestId(`conn-${spare}`);
    await expect(row).toBeVisible();
    await row.getByRole("button", { name: "ทดสอบ" }).click();
    await row.getByRole("button", { name: "เปิดใช้" }).click();
    await row.getByRole("button", { name: "หมุนคีย์" }).click();
    await expect(page.getByText(/คีย์แสดงครั้งเดียว/)).toBeVisible();
    await page.getByRole("button", { name: /รันตัวดึง RSS/ }).click();
    await page.getByTestId("connector-tab-sources").click();
    await expect(page.getByTestId("active-sources")).toContainText("thaigov.go.th");
    await page.getByTestId("connector-tab-catalog").click();
    await expect(page.getByTestId("source-requests-list")).toBeVisible();
    await shot(page, "connectors");
  });

  // ------------------------------------------------------------------ 6. internal databases
  await test.step("internal databases: add a record to every library", async () => {
    await page.getByTestId("nav-explore").click();
    await page.getByTestId("explore-tab-knowledge").click();
    for (const lib of ["laws", "standards", "presales", "postsales", "partners", "capability", "agency", "domain"]) {
      await page.getByTestId(`internal-lib-${lib}`).click();
      const title = `${lib} บันทึกผู้ใช้ ${TAG}`;
      await page.getByTestId("internal-title-input").fill(title);
      await page.getByTestId("internal-content-input").fill(`รายละเอียด ${lib} ZXQ${TAG} ระบบเฝ้าระวังภัยไซเบอร์ สกมช.`);
      await page.getByTestId("internal-upload-btn").click();
      await expect(page.getByTestId("internal-records-list")).toContainText(title);
    }
    await shot(page, "internal-libraries");
  });

  // ------------------------------------------------------------------ 7. explore results of the fresh batch
  await test.step("opportunities appear for the fresh presales TOR news (Steps 3-8 finished in the background)", async () => {
    await page.getByTestId("explore-tab-signals").click();
    const card = page.locator("[data-testid^='opportunity-']", { hasText: TAG }).first();
    await expect(async () => {
      await page.getByTestId("explore-tab-graph").click();
      await page.getByTestId("explore-tab-signals").click();
      await expect(card).toBeVisible({ timeout: 4_000 });
    }).toPass({ timeout: 20 * 60 * 1000, intervals: [10_000] });
    await shot(page, "opportunities-fresh");
  });

  await test.step("hybrid evidence search, graph, signals, delta, vault", async () => {
    await page.getByTestId("explore-tab-graph").click();
    await page.getByText("รายละเอียดการตรวจเพิ่มเติม").click();
    await page.getByTestId("knowledge-search-input").fill("Deepfake สกมช. ศูนย์รับมือ");
    await page.getByTestId("knowledge-search-btn").click();
    await expect(page.getByTestId("knowledge-search-results")).toContainText("Chunks", { timeout: 90_000 });
    await expect(page.getByTestId("knowledge-search-results")).toContainText("score");
    await shot(page, "hybrid-search");
    await page.getByTestId("tab-step4-graph").click();
    await expect(page.getByText(/Typed Edges/)).toBeVisible();
    await shot(page, "graph");
    await page.getByTestId("tab-step6-signals").click();
    await expect(page.getByTestId("signals-list")).toBeVisible();
    await page.getByTestId("tab-step5-delta").click();
    await shot(page, "delta-and-ontology-import");
    await page.getByTestId("tab-obsidian-vault").click();
    await expect(page.getByText(/Evidence Quotes/).first()).toBeVisible();
    await shot(page, "obsidian-vault");
  });

  // ------------------------------------------------------------------ 8. role switching
  await test.step("viewer is read-only; user can write; admin back", async () => {
    await page.getByTestId("switch-role-viewer").click();
    await expect(page.getByTestId("current-user-role")).toContainText("viewer");
    await page.getByTestId("nav-keywords").click();
    await expect(page.getByRole("button", { name: /เพิ่มคำสำคัญ/ })).toBeDisabled();
    await page.getByTestId("nav-connectors").click();
    await page.getByTestId("connector-tab-upload").click();
    await expect(page.getByTestId("manual-ingest-submit")).toBeDisabled().catch(async () => {
      await page.getByText("ส่งข้อความหรือลิงก์เพิ่ม").click();
      await expect(page.getByTestId("manual-ingest-submit")).toBeDisabled();
    });
    await shot(page, "viewer-read-only");
    await page.getByTestId("switch-role-user").click();
    await expect(page.getByTestId("current-user-role")).toContainText("user");
    await page.getByTestId("nav-keywords").click();
    await expect(page.getByRole("button", { name: /เพิ่มคำสำคัญ/ })).toBeEnabled();
    await page.getByTestId("switch-role-admin").click();
    await expect(page.getByTestId("current-user-role")).toContainText("admin");
    await page.getByTestId("nav-home").click();
    await shot(page, "home-after");
  });

  await test.step("logout returns to the login screen", async () => {
    await page.getByTestId("logout-btn").click();
    await expect(page.getByTestId("demo-login-admin")).toBeVisible();
    await shot(page, "logged-out");
  });

  expect(errors).toEqual([]);
});
