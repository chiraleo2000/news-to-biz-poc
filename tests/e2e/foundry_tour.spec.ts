import { expect, test } from "@playwright/test";
import fs from "fs";
import path from "path";

const OUT_DIR = process.env.FOUNDRY_PREVIEW_DIR || "/out";

test.beforeAll(() => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
});

test("Microsoft Foundry Data Management E2E verification & screenshot tour", async ({ page }) => {
  const pageErrors: string[] = [];
  const api5xx: string[] = [];

  page.on("pageerror", (err) => pageErrors.push(err.message));
  page.on("response", (res) => {
    if (res.url().includes("/api/") && res.status() >= 500) {
      api5xx.push(`${res.status()} ${res.url()}`);
    }
  });

  const snap = async (filename: string, fullPage = false) => {
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(350);
    await page.screenshot({ path: path.join(OUT_DIR, filename), fullPage });
  };

  // 1. Login & overview: the closed loop of 5 roles + Input -> Auto pipeline -> Output + latest raw inputs
  await page.goto("/");
  await page.getByTestId("demo-login-admin").click();
  await expect(page.getByTestId("system-ready")).toContainText("พร้อม", { timeout: 15000 });
  await expect(page.getByTestId("dataflow-strip")).toBeVisible();
  await expect(page.getByTestId("pipeline-gov")).toBeVisible();
  await expect(page.getByTestId("role-loop")).toBeVisible();
  await expect(page.getByTestId("role-loop")).toContainText("Data Admin");
  await expect(page.getByTestId("role-loop")).toContainText("Data Steward");
  await expect(page.getByTestId("role-loop")).toContainText("Data Analyst");
  await expect(page.getByTestId("role-loop")).toContainText("Data Scientist");
  await expect(page.getByTestId("role-loop")).toContainText("Data Visualize");
  await expect(page.getByTestId("studio-live-status")).toContainText("ระบบทำงานอัตโนมัติ");
  const latest = page.locator("[data-testid^='latest-input-']").first();
  await expect(latest).toBeVisible({ timeout: 20000 });
  await expect(page.getByTestId("latest-inputs")).toContainText("คลิกดูต้นฉบับ");
  await page.waitForTimeout(500);
  await snap("01-overview-5roles.png", true);

  // 2. Data Owners: one primary action, manual overrides live in the quiet "..." menu
  await page.getByTestId("nav-owners").click();
  await expect(page.getByTestId("owners-page")).toBeVisible();
  await expect(page.getByTestId("owner-card-OWN-CYBER-01")).toBeVisible();
  await expect(page.getByTestId("owner-card-OWN-AI-02")).toBeVisible();
  await expect(page.getByTestId("owner-card-OWN-DELIVERY-03")).toBeVisible();
  await expect(page.getByTestId("owner-card-OWN-PARTNER-04")).toBeVisible();
  await expect(page.getByTestId("owner-fresh-OWN-AI-02")).toContainText("อัตโนมัติ");
  await expect(page.getByTestId("owner-sync-OWN-AI-02")).toHaveCount(0);

  await page.getByTestId("owner-menu-OWN-AI-02").click();
  await page.getByTestId("owner-sync-OWN-AI-02").click();
  await expect(page.getByTestId("owners-notice")).toContainText("สั่งดึงข้อมูลของ", { timeout: 15000 });
  await snap("02-data-owners-clean.png", true);

  // 3. Owner Workbench Slide-over Drawer: source links + recent raw inputs
  await page.getByTestId("owner-workbench-OWN-CYBER-01").click();
  const workbench = page.getByTestId("owner-workbench-drawer");
  await expect(workbench).toBeVisible();
  await expect(workbench).toContainText("แหล่งข้อมูลที่ดูแล");
  await expect(workbench).toContainText("ข้อมูลดิบล่าสุด");
  await expect(workbench.locator("a[href^='http']").first()).toBeVisible({ timeout: 15000 });
  await snap("09-owner-workbench.png", false);
  await workbench.getByRole("button", { name: "ปิด" }).click();
  await expect(workbench).toBeHidden();

  // 4. Explore -> input-first asset list: pills + "more filters" toggle
  await page.getByTestId("nav-explore").click();
  await page.getByTestId("explore-tab-assets").click();
  await expect(page.getByTestId("data-assets-panel")).toBeVisible();
  const rows = page.getByTestId("data-assets-table").locator("tbody tr");
  await expect(rows.first()).toBeVisible({ timeout: 15000 });
  await expect(page.locator("[data-testid^='asset-preview-']").first()).toBeVisible();

  await page.getByTestId("assets-origin-pill-online").click();
  await expect(rows.first()).toBeVisible({ timeout: 10000 });
  await page.getByTestId("assets-origin-pill-on_prem").click();
  await expect(rows.first()).toBeVisible({ timeout: 10000 });
  await page.getByTestId("assets-origin-pill-all").click();
  await expect(rows.first()).toBeVisible({ timeout: 10000 });
  await expect(page.getByTestId("assets-filter-origin")).toHaveCount(0);
  await snap("03-explore-raw-inputs.png", false);

  // 5. Raw input drawer: click "ดูข้อมูลดิบและที่มา" on a record that already reached the opportunity stage
  await page.getByTestId("assets-more-filters-toggle").click();
  await page.getByTestId("assets-filter-origin").selectOption("online");
  const filtered = page.waitForResponse((r) => r.url().includes("/data-assets") && r.url().includes("stage=opportunity"));
  await page.getByTestId("assets-filter-stage").selectOption("opportunity");
  await filtered;
  await expect(rows.first()).toBeVisible({ timeout: 10000 });
  await page.waitForTimeout(500);
  const lineageBtn = page.locator("[data-testid^='asset-lineage-']").first();
  await expect(lineageBtn).toContainText("ดูข้อมูลดิบและที่มา");
  await lineageBtn.click();
  const lineageDrawer = page.getByTestId("lineage-drawer");
  await expect(lineageDrawer).toBeVisible();
  await expect(page.getByTestId("raw-input-section")).toBeVisible({ timeout: 15000 });

  // the real INPUT: readable raw text, a clickable source link and a download link
  const rawText = page.getByTestId("raw-input-text");
  await expect(rawText).toBeVisible();
  const rawContent = (await rawText.innerText()).trim();
  expect(rawContent.length, "raw input text must be real, not empty").toBeGreaterThan(40);
  const sourceLink = page.getByTestId("raw-open-source-link");
  await expect(sourceLink).toBeVisible();
  expect(await sourceLink.getAttribute("href")).toMatch(/^https?:\/\//);
  expect(await sourceLink.getAttribute("target")).toBe("_blank");
  const downloadLink = page.getByTestId("raw-download-link");
  await expect(downloadLink).toBeVisible();
  expect(await downloadLink.getAttribute("href")).toContain("/raw?download=1");

  // the download link really returns the original bytes (authenticated, via blob)
  const [download] = await Promise.all([page.waitForEvent("download", { timeout: 15000 }), downloadLink.click()]);
  expect(download.suggestedFilename().length).toBeGreaterThan(0);
  const savedPath = await download.path();
  expect(savedPath, "download must produce a file").toBeTruthy();
  expect(fs.statSync(savedPath as string).size).toBeGreaterThan(0);

  // the automated output sits below the input; technical details stay collapsed until asked for
  await expect(page.getByTestId("auto-output-section")).toBeVisible();
  await expect(lineageDrawer).toContainText("ผลลัพธ์ที่ระบบวิเคราะห์ให้อัตโนมัติ");
  await expect(page.getByTestId("lineage-tech-details")).toBeVisible();
  await expect(lineageDrawer).toContainText("Pipeline progress", { timeout: 15000 });
  await expect(lineageDrawer).toContainText("MinIO", { timeout: 15000 });
  await snap("04-raw-input-drawer.png", false);
  await lineageDrawer.getByRole("button", { name: "ปิด" }).click();
  await expect(lineageDrawer).toBeHidden();

  // 6. Knowledge fusion: each path is an Input | Output pair, then the neo4j explorer + hybrid search
  await page.getByTestId("explore-tab-graph").click();
  await expect(page.getByTestId("knowledge-fusion-panel")).toBeVisible();
  await expect(page.getByTestId("fusion-banner")).toBeVisible();
  await expect(page.getByTestId("fusion-paths")).toBeVisible();
  await expect(page.getByTestId("graph-explorer")).toBeVisible();
  const fusionInput = page.locator("[data-testid^='fusion-input-']").first();
  await expect(fusionInput).toBeVisible({ timeout: 15000 });
  await expect(fusionInput).toContainText("Input");
  await expect(page.locator("[data-testid^='fusion-output-']").first()).toContainText("Output");
  await snap("05-fusion-input-output.png", false);

  const nodeChip = page.getByTestId("graph-explorer").locator("button[title*='·']").first();
  await expect(nodeChip).toBeVisible({ timeout: 15000 });
  await nodeChip.click();

  await page.getByTestId("knowledge-search-input").fill("PDPA");
  await page.getByTestId("knowledge-search-btn").click();
  await expect(page.getByTestId("knowledge-search-results")).toBeVisible({ timeout: 15000 });
  await snap("12-knowledge-search.png", true);

  // 7. Trending words: drill-down shows the original articles (snippet + clickable link)
  await page.getByTestId("explore-tab-trends").click();
  await expect(page.getByTestId("trends-panel")).toBeVisible();
  await page.getByTestId("trend-window-0").click();
  await expect(page.getByTestId("trend-leaderboard").locator("li").first()).toBeVisible({ timeout: 15000 });
  await page.getByTestId("trend-category-technology").click();
  await page.waitForTimeout(300);
  const deepfakeRow = page.getByTestId("trend-row-Deepfake");
  if (await deepfakeRow.isVisible().catch(() => false)) {
    await deepfakeRow.click();
  } else {
    await page.getByTestId("trend-leaderboard").locator("button").first().click();
  }
  await expect(page.getByTestId("trend-inspector")).toBeVisible();
  await expect(page.getByTestId("trend-inspector").locator("a[href^='http']").first()).toBeVisible({ timeout: 10000 });
  const snippet = page.locator("[data-testid^='trend-snippet-']").first();
  await expect(snippet).toBeVisible({ timeout: 10000 });
  await expect(snippet).not.toContainText("ยังไม่มีข้อความตัวอย่าง");
  await snap("06-trends-with-sources.png", false);

  // 8. Business opportunities: every card starts with its Input Source strip
  await page.getByTestId("explore-tab-signals").click();
  await expect(page.getByTestId("opportunities-panel")).toBeVisible();
  await expect(page.locator("[data-testid^='opportunity-']").first()).toBeVisible({ timeout: 15000 });
  const oppInput = page.locator("[data-testid^='opp-input-']").first();
  await expect(oppInput).toBeVisible();
  await expect(oppInput).toContainText("Input Source");
  // records that came from a website carry a clickable source link (uploaded files offer "view raw" instead)
  await expect(page.locator("[data-testid^='opp-input-'] a[href^='http']").first()).toBeVisible();
  await expect(page.locator("[data-testid$='-open'][data-testid^='opp-input-']").first()).toBeVisible();
  await snap("07-opportunities-with-input.png", false);

  // 9. On-Premises 8 Internal Libraries: content preview + view raw / download
  await page.getByTestId("explore-tab-knowledge").click();
  await expect(page.getByTestId("internal-db-page")).toBeVisible();
  await expect(page.getByTestId("internal-pipeline-strip")).toBeVisible();
  await expect(page.getByTestId("internal-records-list")).toBeVisible({ timeout: 15000 });
  await expect(page.locator("[data-testid^='internal-preview-']").first()).toBeVisible({ timeout: 15000 });
  await expect(page.locator("[data-testid^='internal-download-']").first()).toBeVisible();
  await snap("10-onprem-libraries.png", false);

  // 10. Active sources: calm, automated status, real links; manual actions hide in the "..." menu
  await page.getByTestId("nav-connectors").click();
  await page.getByTestId("connector-tab-sources").click();
  await expect(page.getByTestId("configured-sources")).toBeVisible();
  await expect(page.getByTestId("configured-sources").locator("tbody tr").first()).toBeVisible({ timeout: 15000 });
  await expect(page.getByTestId("configured-sources")).toContainText("ดึงอัตโนมัติ");
  await expect(page.getByTestId("active-sources")).toBeVisible();
  await snap("08-sources-auto.png", false);

  // 11. Upload Split View (On-Premises Multi-Format + Online Quick Ingest)
  await page.getByTestId("connector-tab-upload").click();
  await expect(page.getByTestId("upload-onprem-card")).toBeVisible();
  await expect(page.getByTestId("upload-online-card")).toBeVisible();
  await expect(page.getByTestId("preset-url-pills")).toBeVisible();
  await snap("11-upload-split.png", false);

  expect(pageErrors, `Uncaught pageerrors: ${pageErrors.join("; ")}`).toEqual([]);
  expect(api5xx, `API 5xx responses: ${api5xx.join("; ")}`).toEqual([]);
});
