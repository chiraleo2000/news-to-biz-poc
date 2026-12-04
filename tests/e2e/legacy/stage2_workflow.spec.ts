import { expect, test } from "@playwright/test";
import fs from "fs";
import path from "path";

const SCREENSHOT_DIR = "/e2e/screenshots/stage2";

test.beforeAll(() => {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
});

test("Admin workflow: request a source, add knowledge, review graph tab", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));

  await page.goto("/");
  await expect(page.getByTestId("demo-login-user")).toBeVisible();
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "01-login.png"), fullPage: true });

  await page.getByTestId("demo-login-user").click();
  await expect(page.getByTestId("current-user-role")).toContainText("user");
  await expect(page.getByTestId("dataflow-strip")).toContainText("นำเข้า Ontology");
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "02-home.png"), fullPage: true });

  await page.getByTestId("nav-connectors").click();
  await page.getByTestId("connector-tab-catalog").click();
  await expect(page.getByTestId("non-admin-notice")).toBeVisible();
  await page.getByTestId("submit-ticket-btn").first().click();
  await expect(page.getByTestId("source-requests-list")).toContainText("รอเปิดใช้");
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "03-request-source.png"), fullPage: true });

  await page.getByTestId("nav-explore").click();
  await page.getByTestId("explore-tab-knowledge").click();
  const internalTitle = `งานติดตั้งเครือข่าย ${Date.now().toString().slice(-4)}`;
  await page.getByTestId("internal-lib-presales").click();
  await page.getByTestId("internal-title-input").fill(internalTitle);
  await page.getByTestId("internal-content-input").fill("ติดตั้งเครือข่ายและความปลอดภัยให้สถานศึกษา");
  await page.getByTestId("internal-upload-btn").click();
  await expect(page.getByTestId("internal-records-list")).toContainText(internalTitle);
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "04-presales-note.png"), fullPage: true });

  await page.getByTestId("explore-tab-signals").click();
  await expect(page.getByTestId("opportunity-OPP-GOV-NETWORK")).toContainText("CenterCom");
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "05-opportunity.png"), fullPage: true });

  await page.getByTestId("switch-role-admin").click();
  await expect(page.getByTestId("current-user-role")).toContainText("admin");
  await page.getByTestId("nav-connectors").click();
  await page.getByTestId("connector-tab-catalog").click();
  const ticketRow = page.locator("[data-testid^='ticket-row-']", { hasText: "รอเปิดใช้" }).first();
  await ticketRow.locator("[data-testid^='approve-ticket-']").click();
  await expect(page.getByTestId("source-requests-list")).toContainText("เปิดใช้แล้ว");
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, "06-admin-approve.png"), fullPage: true });

  expect(errors).toEqual([]);
});
