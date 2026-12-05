#!/usr/bin/env node
import 'dotenv/config';
import fs from 'node:fs';
import { openBrowser, login, searchPosts, jitter } from './linkedin.js';
import { toLead } from './extract.js';
import { saveLeads } from './store.js';
import { sendAll } from './mailer.js';

const [cmd = 'help', ...rest] = process.argv.slice(2);
const flag = (f) => rest.includes(f);
const env = process.env;

async function doLogin() {
  const { ctx, page } = await openBrowser({ headless: false });
  await login(page, { email: env.LI_EMAIL, password: env.LI_PASSWORD });
  await ctx.close();
}

async function doScrape() {
  // --kw "Java Developer C2C" runs one keyword only (for tests)
  const kwAt = rest.indexOf('--kw');
  const keywords = kwAt >= 0 && rest[kwAt + 1]
    ? [rest[kwAt + 1]]
    : JSON.parse(fs.readFileSync('keywords.json', 'utf8'));
  const { ctx, page } = await openBrowser({ headless: env.HEADLESS === 'true' });
  try {
    if (!(await login(page, { email: env.LI_EMAIL, password: env.LI_PASSWORD }))) return;
    let raw = 0;
    const leads = [];
    for (const [i, kw] of keywords.entries()) {
      console.log(`→ "${kw}" (last 24h)`);
      const posts = await searchPosts(page, kw, { maxScrolls: Number(env.MAX_SCROLLS || 8) });
      const good = posts.map(toLead).filter(Boolean);
      raw += posts.length;
      leads.push(...good);
      console.log(`  ${posts.length} posts, ${good.length} US leads with email`);
      if (i < keywords.length - 1) await jitter(8000, 15000);
    }
    const added = saveLeads(leads);
    console.log(`\nDone. ${raw} posts read, ${leads.length} matched, ${added} new → data/leads.csv`);
  } finally {
    await ctx.close();
  }
}

// Manual path: print a DevTools script, then import what it copied.
async function doSnippet() {
  const { buildSnippet, searchUrl } = await import('./snippet.js');
  const kwAt = rest.indexOf('--kw');
  const kw = kwAt >= 0 ? rest[kwAt + 1] : 'Java Developer C2C';
  fs.mkdirSync('out', { recursive: true });
  fs.writeFileSync('out/console-snippet.js', buildSnippet({ scrolls: Number(env.MAX_SCROLLS || 2), keyword: kw }));
  console.log(`1. Open:  ${searchUrl(kw)}\n2. Paste out/console-snippet.js into DevTools console (Cmd+Opt+J)\n3. npm run import`);
}

async function doImport() {
  const { execSync } = await import('node:child_process');
  const raw = rest[0] && fs.existsSync(rest[0]) ? fs.readFileSync(rest[0], 'utf8') : execSync('pbpaste').toString();
  let posts;
  try { posts = JSON.parse(raw); } catch { throw new Error('Clipboard is not the copied JSON. Run the console script again.'); }
  const leads = posts.map(toLead).filter(Boolean);
  const added = saveLeads(leads);
  console.log(`${posts.length} posts → ${leads.length} US Java leads with email, ${added} new → data/leads.csv`);
  for (const l of leads) console.log(`  • ${l.name || '?'} | ${l.emails.join(', ')} | ${l.role} | ${l.tags.join('/')}`);
}

const help = `
c2c-outreach

  npm run login            open browser, log in to LinkedIn once (session saved)
  npm run scrape           search keywords.json (last 24h), save US leads with email
  npm run mail             DRY RUN: write mails to out/previews/
  npm run mail -- --send   really send (cap + delay from .env)
  npm run run              scrape, then dry-run mail
  npm run run -- --send    scrape, then send
`;

const cmds = {
  login: doLogin,
  scrape: doScrape,
  mail: () => sendAll({ send: flag('--send') }),
  run: async () => { await doScrape(); await sendAll({ send: flag('--send') }); },
  snippet: doSnippet,
  import: doImport,
  help: () => console.log(help),
};

(cmds[cmd] || cmds.help)().catch((e) => { console.error('Error:', e.message); process.exit(1); });
