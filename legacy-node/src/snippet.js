// Builds a script to paste into DevTools on a LinkedIn search page.
// Uses the same readPostsInPage() as the Playwright path. Reads only; sends nothing.
import { readPostsInPage, clickSeeMoreInPage, searchUrl } from './linkedin.js';

export function buildSnippet({ scrolls = 2, keyword = '' } = {}) {
  return `(async () => {
  // DevTools removes copy() after the first await, so keep a handle now.
  const copyOut = typeof copy === 'function' ? copy : null;
  const put = (s) => { window.c2cOut = s; if (copyOut) copyOut(s); };
  const readPostsInPage = ${readPostsInPage.toString()};
  const clickSeeMoreInPage = ${clickSeeMoreInPage.toString()};
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const byKey = new Map();
  for (let i = 0; i < ${scrolls}; i++) {
    clickSeeMoreInPage();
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
  if (!posts.length) {
    const sample = (document.querySelector('main') || document.body).outerHTML.slice(0, 300000);
    put(sample);
    console.warn('c2c-outreach: no posts found. Page sample copied. Run:  pbpaste > out/sample.html');
    return;
  }
  put(JSON.stringify(posts));
  console.log('c2c-outreach: copied to clipboard. Now run:  npm run import   (if clipboard is empty: type  copy(c2cOut)  here)');
})();`;
}

export { searchUrl };
