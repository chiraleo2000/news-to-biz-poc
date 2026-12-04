import { expect, test, Page, Locator } from "@playwright/test";
import fs from "fs";
import path from "path";

/**
 * News desk, one scenario per role, the way people actually use it.
 * Screenshots go to /e2e/screenshots/desk and are used in the test report.
 * Every page is also checked for leftovers people should never see (undefined, NaN, raw error text, tech words).
 */
const SHOTS = process.env.DESK_SHOTS || "/e2e/screenshots/desk";
const RUN = new Date().toISOString().replace(/\D/g, "").slice(4, 14);
const TECH_WORDS = /\b(JSON|API|endpoint|pipeline|worker|schema|payload|token|LLM|prompt|stack trace|Traceback|Internal Server Error|Exception)\b/i;
const BROKEN = /\bundefined\b|\bNaN\b|\[object Object\]|Invalid Date/;

test.describe.configure({ mode: "serial" });
test.setTimeout(10 * 60 * 1000);
test.use({ actionTimeout: 20000, navigationTimeout: 30000 });

const problems: string[] = [];

const shot = async (page: Page, name: string, fullPage = false) => {
  await page.getByText("กำลังโหลด").first().waitFor({ state: "hidden", timeout: 15000 }).catch(() => undefined);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage, animations: "disabled", caret: "hide" });
};

/** Checks the parts of the screen we write ourselves (menu, headings, hints, buttons); news text is left alone. */
const checkWording = async (page: Page, where: string) => {
  const chrome = await page
    .locator("aside, main h1, main h1 + p, main h2, main button:not(.min-w-0):not(.lg\\:col-span-2 > button), main label")
    .allInnerTexts();
  for (const t of chrome) {
    if (TECH_WORDS.test(t)) problems.push(`${where}: technical word on screen -> "${t.trim().slice(0, 80)}"`);
  }
  const all = await page.locator("body").innerText();
  const bad = all.match(BROKEN);
  if (bad) problems.push(`${where}: broken value on screen -> "${bad[0]}"`);
};

const login = async (page: Page, role: string) => {
  page.on("pageerror", (err) => problems.push(`${role}: page error ${err.message}`));
  page.on("console", (m) => {
    if (m.type() === "error" && !/favicon|Failed to load resource/.test(m.text())) problems.push(`${role}: console ${m.text()}`);
  });
  await page.goto("/");
  await page.getByTestId(`demo-login-${role}`).click();
  await expect(page.locator("aside")).toBeVisible();
  await expect(page.locator("main h1")).toContainText("สวัสดี");
};

const go = async (page: Page, label: string, heading?: string) => {
  await page.locator("aside nav button", { hasText: label }).click();
  await expect(page.locator("main h1")).toContainText(heading ?? label);
};

const firstNews = (page: Page): Locator => page.locator("main button.min-w-0").first();

test.beforeAll(() => fs.mkdirSync(SHOTS, { recursive: true }));

test("login page shows the four roles in plain words", async ({ page }) => {
  await page.goto("/");
  const list = page.getByTestId("demo-accounts-list");
  await expect(list.getByRole("button")).toHaveCount(4);
  await expect(list).toContainText("ผู้ตรวจข้อมูล");
  await page.fill("#login-email", "admin@betimes.local");
  await page.fill("#login-password", "wrong-password");
  await page.getByTestId("login-submit-btn").click();
  await expect(page.locator("form").locator("..").getByText(/ไม่ถูกต้อง|ไม่สำเร็จ|Invalid/i).first()).toBeVisible();
  await shot(page, "00-login");
});

test("admin brings in news from every source and watches imports", async ({ page }) => {
  await login(page, "admin");
  await go(page, "แหล่งข่าวและการนำเข้า");
  const cards = page.locator("main .grid > div").filter({ hasText: "ข่าวในระบบ" });
  await expect(cards).toHaveCount(5);
  await expect(page.getByText("ไม่พบโฟลเดอร์ข้อมูล")).toHaveCount(0);
  const lawCard = cards.filter({ hasText: "กฎหมายเทคโนโลยี" });
  await lawCard.getByRole("button", { name: "นำเข้าตอนนี้" }).click();
  await expect(page.getByText(/ข่าวใหม่ \d+|กำลังนำเข้าแหล่งนี้อยู่/).first()).toBeVisible({ timeout: 120000 });
  await expect(page.getByText("ประวัติการนำเข้า").first()).toBeVisible();
  await checkWording(page, "admin/sources");
  await shot(page, "10-admin-sources", true);

  const run = page.locator("main").getByRole("button", { name: /รายละเอียด|ดูปัญหา/ }).first();
  if (await run.count()) {
    await run.click();
    await shot(page, "11-admin-import-detail");
  }
  await go(page, "หน้าแรก", "สวัสดี");
  await checkWording(page, "admin/home");
  await shot(page, "12-admin-home", true);
});

test("user finds, filters, stars and follows news", async ({ page }) => {
  await login(page, "user");
  await expect(page.getByText("ข่าวเด่นจากทุกแหล่ง").first()).toBeVisible();
  await checkWording(page, "user/home");
  await shot(page, "01-user-home", true);

  await go(page, "คลังข่าว");
  await expect(firstNews(page)).toBeVisible();
  await checkWording(page, "user/news");
  await shot(page, "02-user-news");

  const countLine = page.getByText(/^พบ [\d,]+ ข่าว/).first();
  const beforeCount = await countLine.innerText();
  await page.fill('main input[placeholder^="ค้นหา"]', "หลอก");
  await page.locator("main form button[type=submit]").click();
  const beforeTotal = beforeCount.match(/[\d,]+/)?.[0] ?? "";
  await expect(countLine).toContainText("หลอก");
  await expect(countLine).not.toContainText(`พบ ${beforeTotal} ข่าว`); // wait for the filtered list, not the old one
  await expect(firstNews(page)).toBeVisible();
  await shot(page, "03-user-search");
  await page.fill('main input[placeholder^="ค้นหา"]', "ข%ว");
  await page.locator("main form button[type=submit]").click();
  await expect(page.getByText("ไม่พบข่าวที่ตรงเงื่อนไข").first()).toBeVisible();
  await page.fill('main input[placeholder^="ค้นหา"]', "");
  await page.locator("main form button[type=submit]").click();

  await firstNews(page).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  const star = drawer.getByRole("button", { name: /^ติดดาว/ }).first();
  const wasStarred = (await star.innerText()).includes("ติดดาวแล้ว");
  await star.click();
  await expect(page.getByText(wasStarred ? "เอาดาวออกแล้ว" : "ติดดาวแล้ว").first()).toBeVisible();
  await drawer.locator("textarea").last().fill(`ติดต่อทีมขาย ${RUN}`);
  await drawer.getByRole("button", { name: "บันทึก", exact: true }).click();
  await expect(page.getByText("บันทึกแล้ว").first()).toBeVisible();
  await drawer.getByRole("button", { name: /ให้ AI สรุป|สรุปใหม่/ }).first().click();
  await expect(page.getByText(/AI สรุปข่าวนี้แล้ว|ใช้สรุปอย่างง่าย/).first()).toBeVisible({ timeout: 300000 });
  await checkWording(page, "user/news-detail");
  await shot(page, "04-user-news-detail");
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);

  await go(page, "หัวข้อที่ติดตาม");
  // Create a custom group inline while adding a topic, and confirm the primary button fits cleanly
  await expect(page.getByRole("button", { name: "บันทึกหัวข้อ" })).toBeInViewport();
  await page.getByTestId("topic-group-new-btn").click();
  await page.getByTestId("topic-group-new-input").fill(`กลุ่มทดสอบ ${RUN}`);
  await page.getByTestId("topic-group-new-input").press("Enter");
  await expect(page.getByText(`สร้างกลุ่ม "กลุ่มทดสอบ ${RUN}" แล้ว`).first()).toBeVisible();

  await page.locator("main form input").first().fill(`ภัยหลอกลงทุน ${RUN}`);
  await page.locator("main form textarea").first().fill("หลอกลงทุน, แชร์ลูกโซ่");
  await page.getByRole("button", { name: "บันทึกหัวข้อ" }).click();
  await expect(page.getByText(`ภัยหลอกลงทุน ${RUN}`).first()).toBeVisible();
  await checkWording(page, "user/topics");
  await shot(page, "05-user-topics");
  const topicCard = page
    .locator("main div")
    .filter({ hasText: `ภัยหลอกลงทุน ${RUN}` })
    .filter({ has: page.getByRole("button", { name: "ดูข่าว" }) })
    .last();
  await expect(topicCard).toContainText(`กลุ่มทดสอบ ${RUN}`);
  const groupSelectInCard = topicCard.locator("select").first();
  const selectedText = await groupSelectInCard.locator("option:checked").innerText();
  expect(selectedText).toBe(`กลุ่มทดสอบ ${RUN}`);
  await topicCard.getByRole("button", { name: "ดูข่าว" }).click();
  await expect(page.locator("main h1")).toContainText("คลังข่าว");
  await expect(page.getByText(`ในหัวข้อ “ภัยหลอกลงทุน ${RUN}”`).first()).toBeVisible();
  await expect(firstNews(page)).toBeVisible();
  await shot(page, "06-user-topic-news");

  await go(page, "เพิ่มข่าวหรือเอกสาร");
  await expect(page.getByRole("button", { name: "เพิ่มเข้าคลังข่าว" })).toBeInViewport();
  await page.locator("main form input").first().fill(`ข่าวทดลองเพิ่มเอง ${RUN}`);
  await page.locator("main form textarea").fill("หน่วยงานภาครัฐเปิดรับข้อเสนอระบบคลาวด์กลางสำหรับบริการประชาชน ".repeat(4));
  const customOpt = page.getByTestId("add-news-group-dropdown").locator("option", { hasText: `กลุ่มทดสอบ ${RUN}` });
  const customVal = await customOpt.getAttribute("value");
  if (customVal) await page.getByTestId("add-news-group-dropdown").selectOption(customVal);
  await page.getByRole("button", { name: "เพิ่มเข้าคลังข่าว" }).click();
  await expect(page.getByText(/เพิ่มข่าวแล้ว|มีข่าวนี้อยู่แล้ว/).first()).toBeVisible();
  await checkWording(page, "user/add");
  await shot(page, "07-user-add");
  // Filter news by the newly created group chip
  await page.getByRole("button", { name: "ไปที่คลังข่าว" }).click();
  await expect(page.locator("main h1")).toContainText("คลังข่าว");
  await expect(page.getByText(`ในกลุ่ม “กลุ่มทดสอบ ${RUN}”`).first()).toBeVisible();
  await expect(page.getByText(`ข่าวทดลองเพิ่มเอง ${RUN}`).first()).toBeVisible();
  await shot(page, "08-user-news-group-filter");

  await go(page, "เพิ่มข่าวหรือเอกสาร");
  // a second item so the reviewer scenario can confirm one and correct the other without touching real news
  await page.locator("main form input").first().fill(`ข่าวทดลองเพิ่มเอง ${RUN} ชิ้นที่สอง`);
  await page.locator("main form textarea").fill("กระทรวงดิจิทัลเปิดรับฟังความเห็นแนวปฏิบัติการใช้ปัญญาประดิษฐ์ในหน่วยงานรัฐ ".repeat(4));
  await page.getByRole("button", { name: "เพิ่มเข้าคลังข่าว" }).click();
  await expect(page.getByText(/เพิ่มข่าวแล้ว|มีข่าวนี้อยู่แล้ว/).first()).toBeVisible();

  await expect(page.locator("aside")).not.toContainText("ตรวจข้อมูล");
  await expect(page.locator("aside")).not.toContainText("แหล่งข่าวและการนำเข้า");
});

test("reviewer checks, corrects and rates AI summaries", async ({ page }) => {
  await login(page, "reviewer");
  await go(page, "ตรวจข้อมูล");
  const queue = page.locator("main .lg\\:col-span-2 > button");
  await expect(queue.first()).toBeVisible();
  await expect(page.getByText("เหตุที่ต้องตรวจ").first()).toBeVisible();
  await checkWording(page, "reviewer/review");
  await shot(page, "20-reviewer-review");

  const mine = queue.filter({ hasText: `ข่าวทดลองเพิ่มเอง ${RUN}` });
  await expect(mine.first()).toBeVisible();
  await mine.first().click(); // only news this run added is confirmed or corrected
  const before = await queue.count();
  const titleBox = page.locator("main label", { hasText: "หัวข้อ" }).locator("input").first();
  const firstTitle = await titleBox.inputValue();
  await page.getByRole("button", { name: "ข้อมูลถูกต้อง ยืนยัน" }).click();
  await expect(page.getByText("ยืนยันแล้ว").first()).toBeVisible();
  await expect(titleBox).not.toHaveValue(firstTitle); // the next news is loaded into the form
  await expect(titleBox).toBeEnabled();

  await expect(mine.first()).toBeVisible();
  await mine.first().click();
  const agency = page.locator("main label", { hasText: "หน่วยงานที่เกี่ยวข้อง" }).locator("input");
  await expect(page.getByRole("button", { name: "บันทึกการแก้ไข" })).toBeDisabled();
  await agency.fill(`หน่วยงานทดสอบ ${RUN}`);
  await expect(page.getByRole("button", { name: "ข้อมูลถูกต้อง ยืนยัน" })).toBeDisabled();
  await shot(page, "21-reviewer-correct");
  await page.getByRole("button", { name: "บันทึกการแก้ไข" }).click();
  await expect(page.getByText("บันทึกการแก้ไขแล้ว").first()).toBeVisible();
  expect(await queue.count()).toBeLessThanOrEqual(before);

  await go(page, "ผลสรุปของ AI");
  await expect(page.getByText("คำสั่งที่ให้ AI").first()).toBeVisible();
  await checkWording(page, "reviewer/ai");
  await shot(page, "22-reviewer-ai");
  const rate = page.getByRole("button", { name: "ใช้ได้ดี", exact: true }).first();
  if (await rate.count()) {
    await rate.click();
    await expect(page.getByText("บันทึกคะแนนแล้ว").first()).toBeVisible();
  }
  await expect(page.locator("aside")).not.toContainText("แหล่งข่าวและการนำเข้า");
});

test("admin runs AI on a batch and manages instructions", async ({ page }) => {
  await login(page, "admin");
  await go(page, "ผลสรุปของ AI");
  const run = page.getByRole("button", { name: /ให้ AI สรุปข่าวใหม่|กำลังสรุป/ });
  if (await run.isEnabled()) {
    await run.click();
    await expect(page.getByText(/เริ่มวิเคราะห์|กำลังวิเคราะห์/).first()).toBeVisible();
    // either the progress bar (job still running) or the finished-round line appears
    await expect(page.getByText(/สรุปแล้ว \d+ จาก \d+ ข่าว|รอบล่าสุด/).first()).toBeVisible({ timeout: 30000 });
    const stop = page.getByRole("button", { name: "หยุด", exact: true });
    if (await stop.isVisible()) {
      await shot(page, "14-admin-ai-running");
      await stop.click();
      await expect(page.getByText(/จะหยุดหลังสรุปข่าว|ไม่มีงานสรุป/).first()).toBeVisible();
    }
    await expect(page.getByText(/รอบล่าสุด/).first()).toBeVisible({ timeout: 300000 });
    await expect(page.getByRole("button", { name: "ให้ AI สรุปข่าวใหม่" })).toBeEnabled();
  }
  await expect(page.getByText("ผลสรุปล่าสุด").first()).toBeVisible();
  await checkWording(page, "admin/ai");
  await shot(page, "13-admin-ai");
});

test("viewer can only read", async ({ page }) => {
  await login(page, "viewer");
  await expect(page.locator("aside nav button")).toHaveCount(2);
  await checkWording(page, "viewer/home");
  await shot(page, "30-viewer-home", true);
  await go(page, "คลังข่าว");
  await firstNews(page).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await expect(drawer.getByRole("button", { name: /ติดดาว/ })).toHaveCount(0);
  await shot(page, "31-viewer-news-detail");
});

test("narrow screen still works", async ({ page }) => {
  await page.setViewportSize({ width: 820, height: 1000 });
  await login(page, "user");
  await go(page, "คลังข่าว");
  await expect(firstNews(page)).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  if (overflow > 4) problems.push(`narrow screen: page scrolls sideways by ${overflow}px`);
  await shot(page, "40-tablet-news");
});

test("admin opens the ingestion console from the plan (4 channels, steps 1-7, 4 stores)", async ({ page }) => {
  // technical screens for the person who connects data; they are allowed to use technical words, so no wording check here
  await login(page, "admin");
  const open = async (label: string, shotName: string, expected: RegExp) => {
    await page.locator("aside nav button", { hasText: label }).click();
    await expect(page.locator("main")).toContainText(expected, { timeout: 30000 });
    await shot(page, shotName, true);
  };
  await open("ระบบนำเข้า 4 ช่องทาง", "50-admin-pipeline-overview", /ปลายทาง|4 ฐาน|ช่องทาง/);
  await expect(page.locator("main")).toContainText(/MinIO|PostgreSQL|Neo4j|Obsidian/i);
  await open("คู่มือเชื่อมข้อมูล", "51-admin-connect-guide", /ช่องทาง|คีย์|API|ส่ง/);
  await open("การเชื่อมต่อและแหล่งข้อมูล", "52-admin-connectors", /การเชื่อมต่อ|CONN-/);
  await open("สถานะงาน", "53-admin-jobs", /งาน|สถานะ/);
});

test("admin creates, views, and revokes a Part 2.6 MCP access key", async ({ page }) => {
  await login(page, "admin");
  await go(page, "กุญแจเชื่อมต่อระบบ");
  await expect(page.getByText("ที่อยู่สำหรับเชื่อมต่อ")).toBeVisible();
  await checkWording(page, "admin/mcp-keys");

  const keyName = `e2e-key-${RUN}`;
  await page.getByTestId("mcp-key-name-input").fill(keyName);
  await page.getByTestId("mcp-create-key-btn").click();
  await expect(page.getByTestId("mcp-created-key-banner")).toBeVisible({ timeout: 20000 });
  await expect(page.getByTestId("mcp-raw-key-once")).toContainText(/^n2b_ro_/);
  await shot(page, "15-admin-mcp-keys", true);

  const row = page.locator("main div").filter({ hasText: keyName }).filter({ has: page.getByRole("button", { name: "ยกเลิกกุญแจ" }) }).first();
  await row.getByRole("button", { name: "ยกเลิกกุญแจ" }).click();
  await expect(page.getByText("ยกเลิกกุญแจแล้ว").first()).toBeVisible();
});

test("admin manages backoffice groups and subjects", async ({ page }) => {
  await login(page, "admin");
  await go(page, "ข้อมูลหลังบ้าน");
  await expect(page.getByTestId("backoffice-group-chips")).toContainText("พาร์ทเนอร์");
  await expect(page.getByTestId("backoffice-group-chips")).toContainText("หน่วยงานรัฐ");
  await expect(page.getByTestId("backoffice-submit-btn")).toBeInViewport();
  await checkWording(page, "admin/backoffice");

  await page.getByTestId("backoffice-group-new-btn").click();
  await page.getByTestId("backoffice-group-new-input").fill(`กลุ่มหลังบ้าน ${RUN}`);
  await page.getByTestId("backoffice-group-new-input").press("Enter");
  await expect(page.getByText(`สร้างกลุ่ม "กลุ่มหลังบ้าน ${RUN}" แล้ว`).first()).toBeVisible();

  await page.getByTestId("backoffice-name-input").fill(`หน่วยงานทดสอบ ${RUN}`);
  await page.getByTestId("backoffice-detail-input").fill("ทดสอบจัดกลุ่มข้อมูลหลังบ้าน");
  await page.getByTestId("backoffice-submit-btn").click();
  await expect(page.getByText("เพิ่มข้อมูลหลังบ้านแล้ว").first()).toBeVisible();
  await expect(page.getByText(`หน่วยงานทดสอบ ${RUN}`).first()).toBeVisible();
  await shot(page, "16-admin-backoffice", true);
});

test("self-registration stays pending until admin approves, and rejected or disabled accounts stay blocked", async ({ page, request }) => {
  const approveEmail = `e2e-approve-${RUN}@example.com`;
  const rejectEmail = `e2e-reject-${RUN}@example.com`;
  const pass = `E2ePass!${RUN}`;
  const createdIds: string[] = [];

  try {
    // Seed second pending applicant via API to test reject flow cleanly
    const regReject = await request.post("/api/v1/auth/register", {
      data: { display_name: `ทดสอบปฏิเสธ ${RUN}`, email: rejectEmail, password: pass },
    });
    expect(regReject.status()).toBe(201);

    // 1. Register via UI -> lands on pending screen
    await page.goto("/");
    await page.getByTestId("register-link").click();
    await expect(page.getByTestId("register-form")).toBeVisible();
    await checkWording(page, "auth/register");
    await shot(page, "78-register");

    await page.fill("#register-name", `ทดสอบอนุมัติ ${RUN}`);
    await page.fill("#register-email", approveEmail);
    await page.fill("#register-password", pass);
    await page.getByTestId("register-submit").click();

    const pendingScreen = page.getByTestId("pending-screen");
    await expect(pendingScreen).toBeVisible();
    await expect(pendingScreen).toContainText(approveEmail);
    await expect(pendingScreen).toContainText("รอผู้ดูแลระบบอนุมัติ");
    await shot(page, "79-pending");

    // 2. Pending user trying to sign in gets routed back to pending screen
    await page.getByRole("link", { name: /กลับไปหน้าเข้าสู่ระบบ/ }).click();
    await page.fill("#login-email", approveEmail);
    await page.fill("#login-password", pass);
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByTestId("pending-screen")).toBeVisible();
    await page.getByRole("link", { name: /กลับไปหน้าเข้าสู่ระบบ/ }).click();

    // 3. Admin opens UsersAdmin, rejects one and approves the other
    await login(page, "admin");
    await go(page, "ผู้ใช้ในระบบ");
    await expect(page.getByTestId(`pending-${approveEmail}`)).toBeVisible();
    await expect(page.getByTestId(`pending-${rejectEmail}`)).toBeVisible();
    await checkWording(page, "admin/users");
    await shot(page, "80-admin-users-approval");

    await page.getByTestId(`reject-${rejectEmail}`).click();
    await expect(page.getByText("ปฏิเสธคำขอแล้ว").first()).toBeVisible();
    await expect(page.getByTestId(`pending-${rejectEmail}`)).toHaveCount(0);
    await expect(page.getByTestId(`account-row-${rejectEmail}`)).toContainText("ไม่อนุมัติ");

    await page.getByTestId(`approve-${approveEmail}`).click();
    await expect(page.getByText(/อนุมัติ/).first()).toBeVisible();
    await expect(page.getByTestId(`pending-${approveEmail}`)).toHaveCount(0);
    await expect(page.getByTestId(`account-row-${approveEmail}`)).toContainText("ใช้งานได้");

    // 4. Rejected user cannot sign in; approved user signs in and reaches home
    await page.getByRole("button", { name: "ออกจากระบบ" }).click();
    await expect(page.getByTestId("login-submit-btn")).toBeVisible();
    await page.fill("#login-email", rejectEmail);
    await page.fill("#login-password", pass);
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByTestId("login-error")).toContainText(/ไม่อนุมัติ|ยังไม่ได้รับอนุมัติ/);

    await page.fill("#login-email", approveEmail);
    await page.fill("#login-password", pass);
    await page.getByTestId("login-submit-btn").click();
    await expect(page.locator("aside")).toBeVisible();
    await expect(page.locator("main h1")).toContainText("สวัสดี");

    // 5. Admin disables the approved user and confirms disabled account cannot sign in
    await page.getByRole("button", { name: "ออกจากระบบ" }).click();
    await page.getByTestId("demo-login-admin").click();
    await expect(page.locator("aside")).toBeVisible();
    await go(page, "ผู้ใช้ในระบบ");
    await page.getByTestId(`toggle-active-${approveEmail}`).click();
    await expect(page.getByText("ปิดใช้งานบัญชีแล้ว").first()).toBeVisible();
    await page.getByRole("button", { name: "ออกจากระบบ" }).click();
    await page.fill("#login-email", approveEmail);
    await page.fill("#login-password", pass);
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByTestId("login-error")).toContainText("ปิดใช้งานชั่วคราว");
  } finally {
    const adminResp = await request.post("/api/v1/auth/demo-login", { data: { role: "admin" } });
    if (adminResp.ok()) {
      const headers = { Authorization: `Bearer ${(await adminResp.json()).access_token}` };
      const usersResp = await request.get("/api/v1/auth/users", { headers });
      if (usersResp.ok()) {
        for (const u of await usersResp.json()) {
          if (u.email === approveEmail || u.email === rejectEmail) createdIds.push(u.user_id);
        }
      }
      for (const uid of createdIds) {
        await request.delete(`/api/v1/auth/users/${uid}`, { headers });
      }
    }
  }
});

test("news detail dialog handles close button, Escape, backdrop click and keyboard focus", async ({ page }) => {
  await login(page, "user");
  await go(page, "คลังข่าว");
  const trigger = firstNews(page);
  await expect(trigger).toBeVisible();

  const drawer = page.getByRole("dialog");

  // 1. Open and close with the close button
  await trigger.click();
  await expect(drawer).toBeVisible();
  expect(await page.evaluate(() => Boolean(document.activeElement?.closest("dialog")))).toBe(true);
  await drawer.getByRole("button", { name: "ปิด" }).click();
  await expect(drawer).toHaveCount(0);
  expect(await page.evaluate(() => Boolean(document.activeElement?.closest("dialog")))).toBe(false);

  // 2. Open and close with Escape; focus returns to the trigger button
  await trigger.click();
  await expect(drawer).toBeVisible();
  expect(await page.evaluate(() => Boolean(document.activeElement?.closest("dialog")))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await expect(trigger).toBeFocused();

  // 3. Open and close by clicking the dimmed backdrop outside the right panel
  await trigger.click();
  await expect(drawer).toBeVisible();
  await drawer.click({ position: { x: 20, y: 200 } });
  await expect(drawer).toHaveCount(0);
  expect(await page.evaluate(() => Boolean(document.activeElement?.closest("dialog")))).toBe(false);
});

test("owner requests a URL source and removes it cleanly", async ({ page }) => {
  const title = `แหล่งทดสอบ ${RUN}`;
  const url = `https://example.org/n2b-test-${RUN}`;
  await login(page, "user");
  await go(page, "แหล่งจากลิงก์");
  await checkWording(page, "user/url-sources");

  const form = page.getByTestId("url-source-form");
  await form.locator("input").nth(0).fill(title);
  await form.locator("input").nth(1).fill(url);
  await form.locator("textarea").fill(`ติดตามประกาศสำหรับงานทดสอบ ${RUN}`);
  await page.getByTestId("url-source-submit").click();

  await expect(page.getByText("ส่งคำขอแล้ว รอผู้ดูแลเปิดใช้").first()).toBeVisible();
  const card = page.locator("main div").filter({ hasText: title }).filter({ has: page.getByRole("button", { name: "ลบ" }) }).first();
  await expect(card).toContainText("รอผู้ดูแลเปิดใช้");

  // Admin can review/reject and clean up
  await page.getByRole("button", { name: "ออกจากระบบ" }).click();
  await page.getByTestId("demo-login-admin").click();
  await expect(page.locator("aside")).toBeVisible();
  await go(page, "แหล่งจากลิงก์");
  const adminCard = page.locator("main div").filter({ hasText: title }).filter({ has: page.getByRole("button", { name: "ไม่เปิดใช้" }) }).first();
  await expect(adminCard).toBeVisible();
  await shot(page, "81-url-sources");
  await adminCard.getByRole("button", { name: "ไม่เปิดใช้" }).click();
  await expect(page.getByText("ปฏิเสธคำขอแหล่งนี้แล้ว").first()).toBeVisible();

  await page.getByRole("button", { name: `ลบคำขอ ${title}` }).click();
  await expect(page.getByText("ลบคำขอแหล่งแล้ว").first()).toBeVisible();
  await expect(page.getByText(title)).toHaveCount(0);
});

test("tidy: reject the news and drop the topics, groups and backoffice subjects this run added", async ({ request }) => {
  // rejected items and removed topics/groups disappear from every list, so the demo keeps only real data
  const login = async (role: string) => {
    const res = await request.post("/api/v1/auth/demo-login", { data: { role } });
    expect(res.ok()).toBeTruthy();
    return { Authorization: `Bearer ${(await res.json()).access_token}` };
  };
  const reviewer = await login("reviewer");
  for (const state of ["waiting", "confirmed", "corrected"]) {
    const res = await request.get(`/api/v1/desk/news?review=${state}&q=${RUN}&size=50`, { headers: reviewer });
    for (const item of (await res.json()).items ?? []) {
      if (String(item.title ?? "").includes(RUN)) {
        await request.post(`/api/v1/desk/review/${item.item_id}`, { headers: reviewer, data: { action: "reject", note: "ล้างข้อมูลทดสอบ" } });
      }
    }
  }
  const user = await login("user");
  for (const topic of await (await request.get("/api/v1/desk/topics", { headers: user })).json()) {
    if (String(topic.name ?? "").includes(RUN)) await request.delete(`/api/v1/desk/topics/${topic.topic_id}`, { headers: user });
  }
  const admin = await login("admin");
  const bo = await (await request.get("/api/v1/desk/backoffice/subjects", { headers: admin })).json();
  for (const subj of bo.subjects ?? []) {
    if (String(subj.name ?? "").includes(RUN)) await request.delete(`/api/v1/desk/backoffice/subjects/${subj.subject_id}`, { headers: admin });
  }
  for (const scope of ["news", "backoffice"]) {
    const grps = await (await request.get(`/api/v1/desk/groups?scope=${scope}`, { headers: admin })).json();
    for (const g of grps) {
      if (String(g.name ?? "").includes(RUN) && !g.is_default) {
        await request.delete(`/api/v1/desk/groups/${g.group_id}`, { headers: admin });
      }
    }
  }
});

test("clean screens after tidy-up (used in README)", async ({ page }) => {
  await login(page, "reviewer");
  await go(page, "หน้าแรก", "สวัสดี");
  await shot(page, "60-clean-reviewer-home");
  await go(page, "ตรวจข้อมูล");
  await page.getByText("กำลังโหลด").first().waitFor({ state: "hidden", timeout: 15000 }).catch(() => undefined);
  await shot(page, "61-clean-reviewer-review");
  await go(page, "ผลสรุปของ AI");
  await shot(page, "62-clean-reviewer-ai");
  await go(page, "หัวข้อที่ติดตาม");
  await shot(page, "63-clean-topics");
});

test("no leftovers, errors or tech words on any screen", () => {
  fs.writeFileSync(path.join(SHOTS, "problems.json"), JSON.stringify(problems, null, 2));
  expect(problems).toEqual([]);
});
