// Builds a script to paste into DevTools on a LinkedIn search page.
// Uses the same readPostsInPage() as the Playwright path. Reads only; sends nothing.
import { readPostsInPage, searchUrl } from './linkedin.js';

export function buildSnippet({ scrolls = 2, keyword = '' } = {}) {
  return `(async () => {
  const readPostsInPage = ${readPostsInPage.toString()};
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const byKey = new Map();
  for (let i = 0; i < ${scrolls}; i++) {
    document.querySelectorAll('button.feed-shared-inline-show-more-text__see-more-less-toggle, button[aria-label*="see more" i]').forEach((b) => { try { b.click(); } catch {} });
    await sleep(800);
    for (const p of readPostsInPage()) {
      const k = p.urn || p.text.slice(0, 120);
      if (!byKey.has(k) || p.text.length > byKey.get(k).text.length) byKey.set(k, { ...p, keyword: ${JSON.stringify(keyword)} });
    }
    window.scrollBy(0, 2200);
    await sleep(2500 + Math.random() * 1500);
  }
  const posts = [...byKey.values()];
  const withMail = posts.filter((p) => /@|\\[at\\]|\\(at\\)/i.test(p.text)).length;
  console.log('c2c-outreach: read ' + posts.length + ' posts, ' + withMail + ' mention an email');
  if (!posts.length) { console.warn('No posts found. Selectors may be out of date.'); return; }
  copy(JSON.stringify(posts));
  console.log('Copied to clipboard. Now run:  npm run import');
})();`;
}

export { searchUrl };
