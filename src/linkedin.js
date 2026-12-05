import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';

// Own Chrome profile for the bot, separate from your normal Chrome. Login is kept here.
const PROFILE_DIR = path.resolve('.chrome-profile');
const OUT = path.resolve('out');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const jitter = (a, b) => sleep(a + Math.random() * (b - a));
const HAS_CHROME = fs.existsSync('/Applications/Google Chrome.app');

export async function openBrowser({ headless = false } = {}) {
  const ctx = await chromium.launchPersistentContext(PROFILE_DIR, {
    headless,
    // real Chrome when installed; BROWSER_CHANNEL=chromium forces the bundled one
    channel: process.env.BROWSER_CHANNEL === 'chromium' ? undefined : (process.env.BROWSER_CHANNEL || (HAS_CHROME ? 'chrome' : undefined)),
    viewport: { width: 1280, height: 900 },
  });
  const page = ctx.pages()[0] || (await ctx.newPage());
  return { ctx, page };
}

const onFeed = (u) => /linkedin\.com\/feed/.test(u);

// Log in once; the session is kept in .chrome-profile/ so later runs skip this.
// Password, 2FA and the phone "Yes" are done by you in the window. Nothing is bypassed.
export async function login(page, { email, password, waitMs = 15 * 60_000 } = {}) {
  await page.goto('https://www.linkedin.com/feed/', { waitUntil: 'domcontentloaded' });
  await sleep(3000);
  if (onFeed(page.url())) {
    console.log('✓ already logged in');
    return true;
  }
  await page.goto('https://www.linkedin.com/login', { waitUntil: 'domcontentloaded' });
  if (email && password) {
    await page.fill('#username', email);
    await page.fill('#password', password);
    await page.click('button[type="submit"]');
  } else {
    console.log('Log in by hand in the Chrome window (tick "Recognize this device" if asked).');
  }
  console.log(`Waiting up to ${Math.round(waitMs / 60000)} min for the feed...`);
  try {
    await page.waitForURL(onFeed, { timeout: waitMs });
    console.log('✓ logged in, session saved');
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
// Must stay self-contained: it is also pasted into DevTools by src/snippet.js.
function readPostsInPage() {
  const KNOWN = '[data-urn*="urn:li:activity"], [data-id*="urn:li:activity"], div.feed-shared-update-v2, [data-view-name="feed-full-update"]';
  // plain or URL-encoded (2025+ layout puts it in ?highlightedUpdateUrn=urn%3Ali%3Aactivity%3A...)
  const URN_RE = /urn(?:%3A|:)li(?:%3A|:)(activity|ugcPost|share)(?:%3A|:)(\d+)/;
  let cards = [...new Set(document.querySelectorAll(KNOWN))]
    .filter((c) => !c.parentElement?.closest(KNOWN)); // skip reshares nested in a card

  if (!cards.length) {
    // 2025+ search layout: each post is a role=listitem with Comment/Repost buttons.
    cards = [...document.querySelectorAll('[role="listitem"]')]
      .filter((li) => li.querySelector('button[aria-label="Comment"], button[aria-label="Repost"]'))
      .filter((li) => !li.parentElement?.closest('[role="listitem"]'));
  }

  if (!cards.length) {
    // Other hashed-class layouts: every post has one Like button.
    // Climb from each Like button until the parent would hold a second one.
    const likes = new Set([...document.querySelectorAll('button')].filter((b) => {
      const label = (b.getAttribute('aria-label') || '').trim();
      return /^((react )?like\b|reaction button state)/i.test(label) || /^like$/i.test((b.innerText || '').trim());
    }));
    const found = new Set();
    for (const b of likes) {
      let el = b;
      while (el.parentElement && el.parentElement !== document.body) {
        const n = [...el.parentElement.querySelectorAll('button')].filter((x) => likes.has(x)).length;
        if (n > 1) break;
        el = el.parentElement;
      }
      found.add(el);
    }
    cards = [...found];
  }

  const posts = [];
  for (const card of cards) {
    const um = card.outerHTML.match(URN_RE);
    const urn = um ? `urn:li:${um[1]}:${um[2]}` : '';
    // "Open control menu for post by Jane Doe" holds the clean author name
    const menu = card.querySelector('button[aria-label^="Open control menu for post by "]');
    const menuName = menu ? menu.getAttribute('aria-label').replace('Open control menu for post by ', '').trim() : '';
    const actor = card.querySelector('a[href*="/in/"], a[href*="/company/"]');
    const nameEl = card.querySelector('.update-components-actor__title span[aria-hidden="true"], .update-components-actor__name span[aria-hidden="true"], .feed-shared-actor__name');
    const headEl = card.querySelector('.update-components-actor__description, .feed-shared-actor__description');
    const timeEl = card.querySelector('.update-components-actor__sub-description, .feed-shared-actor__sub-description');
    const textEl = card.querySelector('.update-components-text, .feed-shared-update-v2__description, .feed-shared-text, [data-view-name="feed-commentary"]');
    // mailto links sometimes hold the address when the text only says "email me"
    const mailtos = [...card.querySelectorAll('a[href^="mailto:"]')].map((a) => a.href.replace(/^mailto:/, '').split('?')[0]);
    const lines = (card.innerText || '').split('\n').map((l) => l.trim()).filter(Boolean);
    posts.push({
      urn,
      postUrl: urn ? `https://www.linkedin.com/feed/update/${urn}/` : '',
      author: (menuName || nameEl?.innerText || actor?.innerText || lines[0] || '').split('\n').map((l) => l.trim()).filter(Boolean)[0] || '',
      headline: (headEl?.innerText || '').split('\n')[0].trim(),
      profileUrl: actor ? actor.href.split('?')[0] : '',
      postedAgo: (timeEl?.innerText || lines.find((l) => /^\d+[smhdw]\b/.test(l)) || '').split('•')[0].trim(),
      text: [(textEl || card).innerText, ...mailtos].join('\n'),
    });
  }
  return posts;
}

// Clicks every "...more" so the full post text (and the email) is in the page.
function clickSeeMoreInPage() {
  let n = 0;
  for (const b of document.querySelectorAll('button')) {
    const t = (b.innerText || '').replace(/[.…\s]/g, '').toLowerCase();
    const label = (b.getAttribute('aria-label') || '').toLowerCase();
    if (t === 'more' || t === 'seemore' || label.includes('see more') || b.matches('.feed-shared-inline-show-more-text__see-more-less-toggle')) {
      try { b.click(); n++; } catch {}
    }
  }
  return n;
}

async function expandSeeMore(page) {
  await page.evaluate(clickSeeMoreInPage);
  await sleep(800);
}

export async function searchPosts(page, keyword, { maxScrolls = 8 } = {}) {
  await page.goto(searchUrl(keyword), { waitUntil: 'domcontentloaded' });
  if (/\/(login|checkpoint|authwall|signup)/.test(page.url()) || page.url() === 'https://www.linkedin.com/') throw new Error('Logged out. Run `npm run login`.');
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

export { jitter, readPostsInPage, clickSeeMoreInPage };
