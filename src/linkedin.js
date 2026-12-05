import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';

const SESSION_DIR = path.resolve('.session');
const OUT = path.resolve('out');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const jitter = (a, b) => sleep(a + Math.random() * (b - a));

export async function openBrowser({ headless = false } = {}) {
  const ctx = await chromium.launchPersistentContext(SESSION_DIR, {
    headless,
    channel: process.env.BROWSER_CHANNEL || undefined, // e.g. "chrome"
    viewport: { width: 1280, height: 900 },
  });
  const page = ctx.pages()[0] || (await ctx.newPage());
  return { ctx, page };
}

const isLoggedOutUrl = (u) => /\/(login|checkpoint|authwall|uas\/login|signup)/.test(u);

// Log in once; the session is kept in .session/ so later runs skip this.
// If LinkedIn shows a 2FA code or a security check, solve it yourself in the window.
export async function login(page, { email, password, waitMs = 300_000 } = {}) {
  await page.goto('https://www.linkedin.com/feed/', { waitUntil: 'domcontentloaded' });
  await sleep(2000);
  if (!isLoggedOutUrl(page.url()) && (await page.locator('nav, header').count())) {
    console.log('✓ already logged in');
    return true;
  }
  await page.goto('https://www.linkedin.com/login', { waitUntil: 'domcontentloaded' });
  if (email && password) {
    await page.fill('#username', email);
    await page.fill('#password', password);
    await page.click('button[type="submit"]');
  } else {
    console.log('No LI_EMAIL / LI_PASSWORD in .env. Log in by hand in the browser window.');
  }
  console.log('Waiting for the feed (finish any 2FA / check in the window)...');
  try {
    await page.waitForURL(/linkedin\.com\/feed/, { timeout: waitMs });
    console.log('✓ logged in');
    return true;
  } catch {
    console.log('✗ login not finished in time. Run `npm run login` again.');
    return false;
  }
}

export function searchUrl(keyword) {
  const q = new URLSearchParams({
    keywords: keyword,
    datePosted: '"past-24h"',
    sortBy: '"date_posted"',
    origin: 'FACETED_SEARCH',
  });
  return `https://www.linkedin.com/search/results/content/?${q}`;
}

// Runs in the page. Kept loose on purpose: LinkedIn renames classes often.
function readPostsInPage() {
  const cards = new Set([
    ...document.querySelectorAll('[data-urn*="urn:li:activity"]'),
    ...document.querySelectorAll('[data-id*="urn:li:activity"]'),
    ...document.querySelectorAll('div.feed-shared-update-v2'),
    ...document.querySelectorAll('[data-view-name="feed-full-update"]'),
  ]);
  const posts = [];
  for (const card of cards) {
    // skip cards nested inside another card (reshares)
    if (card.parentElement?.closest('[data-urn*="urn:li:activity"], div.feed-shared-update-v2') ) continue;
    const urnHolder = card.matches('[data-urn],[data-id]') ? card : card.querySelector('[data-urn*="activity"],[data-id*="activity"]');
    const urn = (urnHolder?.getAttribute('data-urn') || urnHolder?.getAttribute('data-id') || '').match(/urn:li:activity:\d+/)?.[0];
    const actor = card.querySelector('a[href*="/in/"], a[href*="/company/"]');
    const nameEl = card.querySelector('.update-components-actor__title span[aria-hidden="true"], .update-components-actor__name span[aria-hidden="true"], .feed-shared-actor__name');
    const headEl = card.querySelector('.update-components-actor__description, .feed-shared-actor__description');
    const timeEl = card.querySelector('.update-components-actor__sub-description, .feed-shared-actor__sub-description');
    const textEl = card.querySelector('.update-components-text, .feed-shared-update-v2__description, .feed-shared-text, [data-view-name="feed-commentary"]');
    // mailto links sometimes hold the address when the text only says "email me"
    const mailtos = [...card.querySelectorAll('a[href^="mailto:"]')].map((a) => a.href.replace(/^mailto:/, '').split('?')[0]);
    posts.push({
      urn,
      postUrl: urn ? `https://www.linkedin.com/feed/update/${urn}/` : '',
      author: (nameEl?.innerText || actor?.innerText || '').split('\n')[0].trim(),
      headline: (headEl?.innerText || '').split('\n')[0].trim(),
      profileUrl: actor ? actor.href.split('?')[0] : '',
      postedAgo: (timeEl?.innerText || '').split('•')[0].trim(),
      text: [(textEl || card).innerText, ...mailtos].join('\n'),
    });
  }
  return posts;
}

async function expandSeeMore(page) {
  const btns = page.locator('button.feed-shared-inline-show-more-text__see-more-less-toggle, button[aria-label*="see more" i]');
  const n = Math.min(await btns.count(), 30);
  for (let i = 0; i < n; i++) {
    try { await btns.nth(i).click({ timeout: 1000 }); } catch { /* already open or gone */ }
  }
}

export async function searchPosts(page, keyword, { maxScrolls = 8 } = {}) {
  await page.goto(searchUrl(keyword), { waitUntil: 'domcontentloaded' });
  if (isLoggedOutUrl(page.url())) throw new Error('Logged out. Run `npm run login`.');
  await jitter(3000, 5000);

  const byKey = new Map();
  for (let i = 0; i < maxScrolls; i++) {
    await expandSeeMore(page);
    for (const p of await page.evaluate(readPostsInPage)) {
      const k = p.urn || p.text.slice(0, 120);
      if (!byKey.has(k) || p.text.length > byKey.get(k).text.length) byKey.set(k, { ...p, keyword });
    }
    await page.mouse.wheel(0, 2200);
    await jitter(2000, 4000);
    // "Show more results" button at the bottom of search
    const more = page.locator('button.scaffold-finite-scroll__load-button, button:has-text("Show more results")');
    if (await more.count()) { try { await more.first().click({ timeout: 2000 }); } catch {} }
  }

  if (!byKey.size) await dumpDebug(page, keyword);
  return [...byKey.values()];
}

// When no posts are read, save the page so the selectors can be fixed.
async function dumpDebug(page, keyword) {
  fs.mkdirSync(OUT, { recursive: true });
  const base = path.join(OUT, `debug-${keyword.replace(/\W+/g, '_')}`);
  fs.writeFileSync(`${base}.html`, await page.content());
  await page.screenshot({ path: `${base}.png`, fullPage: false });
  console.log(`  ! no posts read. Saved ${base}.html/.png`);
}

export { jitter, readPostsInPage };
