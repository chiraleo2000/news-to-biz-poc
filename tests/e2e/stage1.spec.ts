import { expect, test } from "@playwright/test";
import fs from "fs";
import path from "path";

const SCREENSHOT_DIR = process.env.SCREENSHOT_DIR || "/e2e/screenshots/stage1";

test.beforeAll(() => {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
});

test("Admin console: pipeline, connectors, upload, knowledge, jobs", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));

  await page.goto("/");
  await page.getByTestId("demo-login-admin").click();
  await expect(page.getByTestId("system-ready")).toContainText("พร้อม");
  await expect(page.getByTestId("pipeline-gov")).toBeVisible();
  await expect(page.getByTestId("dataflow-strip")).toContainText("นำเข้า Ontology");
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "01-home.png"), fullPage: true });

  await page.getByTestId("nav-connectors").click();
  await expect(page.getByTestId("conn-CONN-MCP-01")).toBeVisible();
  await page.getByTestId("connector-tab-sources").click();
  await expect(page.getByRole("link", { name: "GOV-News" })).toBeVisible();
  await expect(page.getByTestId("active-sources")).toContainText("thaigov.go.th");
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "02-connectors.png"), fullPage: true });

  await page.getByTestId("connector-tab-upload").click();
  const uniqueReport = path.join("/tmp", `e2e_research_${Date.now()}.md`);
  fs.writeFileSync(uniqueReport, `# รายงานวิจัยความปลอดภัย ${Date.now()}\n\nAgent security และ PDPA สำหรับหน่วยงานรัฐ`, "utf-8");
  const uploadName = path.basename(uniqueReport);
  await page.getByTestId("upload-file-input").setInputFiles(uniqueReport);
  const uploadItem = page.getByTestId(`upload-item-${uploadName}`).first();
  await expect(uploadItem).toContainText(/พร้อมใช้|มีอยู่แล้ว|จัดหมวดแล้ว/, { timeout: 20000 });
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "03-upload-report.png"), fullPage: true });

  await page.getByTestId("nav-explore").click();
  await page.getByTestId("explore-tab-knowledge").click();
  await expect(page.getByTestId("internal-records-list")).toContainText("STntelligence");
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "04-company-knowledge.png"), fullPage: true });

  await page.getByTestId("explore-tab-signals").click();
  await expect(page.getByTestId("opportunity-OPP-PDPA-CLOUD")).toContainText("พาร์ทเนอร์ที่เข้าได้");
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "05-explore.png"), fullPage: true });

  await page.getByTestId("nav-keywords").click();
  await expect(page.getByTestId("keyword-proposals-list")).toBeVisible();
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "06-keywords.png"), fullPage: true });

  await page.getByTestId("nav-jobs").click();
  await expect(page.getByTestId("tab-jobs")).toBeVisible();
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "07-jobs.png"), fullPage: true });

  expect(errors).toEqual([]);
});
