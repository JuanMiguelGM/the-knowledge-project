#!/usr/bin/env node
/* eslint-disable no-console */
const fs = require("fs");
const path = require("path");
const { execSync } = require("child_process");
const yaml = require("yaml");
const { chromium } = require("playwright");
const readline = require("readline");

const root = path.resolve(__dirname, "..");
const configPath = path.join(root, "config.yml");
const config = yaml.parse(fs.readFileSync(configPath, "utf8"));

const transcriptsUrl = config.site.transcripts_url;
const loginUrl = config.site.login_url || "https://fs.blog/wp-login.php";
const opItem = config.auth.op_item;
const usernameField = config.auth.username_field;
const passwordField = config.auth.password_field;

function opRead(item, field) {
  const value = execSync(`op read "${item}/${field}"`, { encoding: "utf8" });
  return value.trim();
}

function getCredentials() {
  const username = process.env.FS_USERNAME || opRead(opItem, usernameField);
  const password = process.env.FS_PASSWORD || opRead(opItem, passwordField);
  return { username, password };
}

async function pickSelector(page, selectors) {
  for (const selector of selectors) {
    if (await page.locator(selector).count() > 0) return selector;
  }
  return null;
}

async function dumpDebug(page, label) {
  const debugDir = path.join(root, "tmp");
  fs.mkdirSync(debugDir, { recursive: true });
  await page.screenshot({ path: path.join(debugDir, `${label}.png`), fullPage: true });
  const html = await page.content();
  fs.writeFileSync(path.join(debugDir, `${label}.html`), html);
}

async function loginAndSaveCookies() {
  const { username, password } = getCredentials();
  const headless = process.env.HEADLESS === "0" ? false : true;
  const slowMo = process.env.SLOW_MO ? Number(process.env.SLOW_MO) : 0;
  const browser = await chromium.launch({ headless, slowMo });
  const context = await browser.newContext();
  const page = await context.newPage();

  await page.goto(transcriptsUrl, { waitUntil: "domcontentloaded" });

  const loginLink = page.locator("a", { hasText: /log in/i }).first();
  let authPage = page;
  if (await loginLink.count() > 0) {
    const popupPromise = page.waitForEvent("popup").catch(() => null);
    await loginLink.click();
    const popup = await popupPromise;
    if (popup) {
      authPage = popup;
      await authPage.waitForLoadState("domcontentloaded");
    }
  } else {
    await page.goto(loginUrl, { waitUntil: "domcontentloaded" });
  }
  if (authPage === page && authPage.url().includes("fs.blog")) {
    await authPage.goto(loginUrl, { waitUntil: "domcontentloaded" });
  }

  await authPage.waitForLoadState("domcontentloaded");
  await authPage.waitForTimeout(150);

  const emailWait = process.env.EMAIL_WAIT_MS ? Number(process.env.EMAIL_WAIT_MS) : 4000;
  await authPage.waitForSelector('input[name="session[email]"], input[type="email"]', { timeout: emailWait }).catch(() => null);

  const emailSelector = await pickSelector(authPage, [
    'input[name="session[email]"]',
    'input[name="email"]',
    'input[type="email"]'
  ]);

  if (emailSelector) {
    await authPage.click(emailSelector);
    await authPage.fill(emailSelector, username);
    const continueSelector = await pickSelector(authPage, [
      'button:has-text("Continue")',
      'button:has-text("Next")',
      'input[type="submit"]',
      'button[type="submit"]'
    ]);

    if (continueSelector) {
      await authPage.click(continueSelector);
    } else {
      await authPage.keyboard.press("Enter");
    }

    const passWait = process.env.PASSWORD_WAIT_MS ? Number(process.env.PASSWORD_WAIT_MS) : 6000;
    await authPage.waitForSelector('input[name="session[password]"]', { timeout: passWait }).catch(() => null);
  }

  const userSelector = await pickSelector(authPage, [
    'input[name="log"]',
    'input[name="user_login"]',
    'input[name="username"]',
    'input[name="email"]',
    'input[type="email"]',
    'input[type="text"]'
  ]);

  if (userSelector && !emailSelector) {
    await authPage.fill(userSelector, username);
    const nextSelector = await pickSelector(authPage, [
      'button:has-text("Next")',
      'button:has-text("Continue")',
      'input[type="submit"]',
      'button[type="submit"]'
    ]);

    if (nextSelector) {
      await authPage.click(nextSelector);
    } else {
      await authPage.keyboard.press("Enter");
    }
  }

  await authPage.waitForTimeout(1500);

  const isLoggedIn = async () => {
    if (authPage.url().includes("/account")) return true;
    if (authPage.url().includes("prime-podcast-transcripts")) return true;
    const signOut = authPage.locator('a[href*="sign_out"]');
    if ((await signOut.count()) > 0) return true;
    const transcriptTitle = authPage.locator('h1:has-text("The Knowledge Project Transcripts")');
    return (await transcriptTitle.count()) > 0;
  };

  if (await isLoggedIn()) {
    await page.goto(transcriptsUrl, { waitUntil: "domcontentloaded" });
  }

  const passSelector = await pickSelector(authPage, [
    'input[name="session[password]"]',
    'input[name="pwd"]',
    'input[name="user_pass"]',
    'input[name="password"]',
    'input[type="password"]'
  ]);

  if (!passSelector) {
    if (!(await isLoggedIn())) {
      await dumpDebug(authPage, "password_field_missing");
      throw new Error("Password field not found. See tmp/password_field_missing.html and .png");
    }
  }

  if (passSelector) {
    await authPage.fill(passSelector, password);

    const submitSelector = await pickSelector(authPage, [
      'input[type="submit"]',
      'button[type="submit"]',
      'button:has-text("Log In")',
      'button:has-text("Sign In")',
      'button:has-text("Continue")'
    ]);

    if (submitSelector) {
      await authPage.click(submitSelector);
    } else {
      await authPage.keyboard.press("Enter");
    }

    await authPage.waitForTimeout(2000);
  }

  await page.goto(transcriptsUrl, { waitUntil: "domcontentloaded" });

  const pageText = await page.textContent("body");
  if (pageText && pageText.toLowerCase().includes("members only")) {
    if (process.env.MANUAL_LOGIN === "1") {
      console.log("Paywall still visible. Complete login manually in the browser, then press Enter here.");
      await new Promise((resolve) => {
        const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
        rl.question("", () => {
          rl.close();
          resolve();
        });
      });
      await page.goto(transcriptsUrl, { waitUntil: "domcontentloaded" });
    } else {
      await dumpDebug(page, "paywall_after_login");
      throw new Error("Login failed; still seeing paywall text.");
    }
  }

  const storagePath = path.join(root, "tmp", "fs_blog_storage.json");
  fs.mkdirSync(path.dirname(storagePath), { recursive: true });
  await context.storageState({ path: storagePath });

  const storage = JSON.parse(fs.readFileSync(storagePath, "utf8"));
  const domains = [...new Set((storage.cookies || []).map((c) => c.domain))].sort();
  console.log(`Saved cookies to ${storagePath}`);
  console.log(`Cookie domains: ${domains.join(", ")}`);
  await browser.close();
}

loginAndSaveCookies().catch((err) => {
  console.error(err.message);
  process.exit(1);
});
