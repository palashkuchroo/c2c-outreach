import fs from 'node:fs';
import path from 'node:path';
import nodemailer from 'nodemailer';
import { firstName } from './extract.js';
import { loadLeads, loadSent, markSent, loadSuppress } from './store.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export function loadTemplate(file = 'templates/email.txt') {
  const raw = fs.readFileSync(file, 'utf8');
  const m = raw.match(/^Subject:\s*(.*)\r?\n\r?\n?([\s\S]*)$/);
  if (!m) throw new Error(`${file}: first line must be "Subject: ..."`);
  return { subject: m[1], body: m[2] };
}

export function render(tpl, lead, env = process.env) {
  const vars = {
    first_name: firstName(lead.name),
    name: lead.name,
    role: lead.role,
    subject_role: lead.role,
    tags: lead.tags.length ? lead.tags.join(' / ') : 'C2C / W2',
    post_url: lead.postUrl,
    profile_url: lead.profileUrl,
    from_name: env.FROM_NAME || '',
    from_email: env.FROM_EMAIL || env.SMTP_USER || '',
  };
  const fill = (s) => s.replace(/\{\{\s*(\w+)\s*\}\}/g, (_, k) => vars[k] ?? '');
  return { subject: fill(tpl.subject), text: fill(tpl.body) };
}

// Builds the send queue: newest leads first, one mail per address, skips sent + suppressed.
export function buildQueue({ sinceHours = 24, cap = 40 } = {}) {
  const sent = loadSent();
  const suppress = loadSuppress();
  const since = Date.now() - sinceHours * 3600_000;
  const queue = [];
  const taken = new Set();
  const leads = loadLeads().filter((l) => Date.parse(l.foundAt) >= since).reverse();
  const FREE = /@(gmail|yahoo|outlook|hotmail|icloud|aol|proton)\./i;
  for (const lead of leads) {
    // one mail per person: skip if any of their addresses was mailed or blocked
    if (lead.emails.some((e) => sent[e] || suppress.has(e) || taken.has(e))) continue;
    const to = [...lead.emails].sort((a, b) => FREE.test(a) - FREE.test(b))[0]; // company mail first
    lead.emails.forEach((e) => taken.add(e));
    queue.push({ to, lead });
  }
  return queue.slice(0, cap);
}

export async function sendAll({ send = false, sinceHours = 24, template } = {}) {
  const env = process.env;
  const cap = Number(env.MAIL_CAP || 40);
  const dMin = Number(env.MAIL_DELAY_MIN || 25) * 1000;
  const dMax = Number(env.MAIL_DELAY_MAX || 60) * 1000;
  const tpl = loadTemplate(template);
  const queue = buildQueue({ sinceHours, cap });
  if (!queue.length) { console.log('Nothing to mail (no new addresses).'); return; }

  if (!send) {
    const dir = path.resolve('out/previews');
    fs.rmSync(dir, { recursive: true, force: true });
    fs.mkdirSync(dir, { recursive: true });
    for (const { to, lead } of queue) {
      const m = render(tpl, lead, env);
      fs.writeFileSync(path.join(dir, `${to}.txt`), `To: ${to}\nSubject: ${m.subject}\n\n${m.text}`);
    }
    console.log(`DRY RUN: ${queue.length} mails written to out/previews/. Check them, then run with --send.`);
    return;
  }

  for (const k of ['SMTP_HOST', 'SMTP_USER', 'SMTP_PASS']) if (!env[k]) throw new Error(`Missing ${k} in .env`);
  const port = Number(env.SMTP_PORT || 465);
  const tx = nodemailer.createTransport({
    host: env.SMTP_HOST, port, secure: port === 465,
    auth: { user: env.SMTP_USER, pass: env.SMTP_PASS },
  });
  await tx.verify();
  const from = `"${env.FROM_NAME || env.SMTP_USER}" <${env.FROM_EMAIL || env.SMTP_USER}>`;
  const attachments = env.ATTACHMENT ? [{ path: path.resolve(env.ATTACHMENT) }] : [];

  let ok = 0;
  for (const [i, { to, lead }] of queue.entries()) {
    const m = render(tpl, lead, env);
    try {
      await tx.sendMail({ from, to, subject: m.subject, text: m.text, attachments });
      markSent(to, { postUrl: lead.postUrl, name: lead.name, subject: m.subject });
      ok++;
      console.log(`  ✓ ${i + 1}/${queue.length} ${to}`);
    } catch (e) {
      console.log(`  ✗ ${to}: ${e.message}`);
    }
    if (i < queue.length - 1) await sleep(dMin + Math.random() * (dMax - dMin));
  }
  console.log(`Sent ${ok}/${queue.length}.`);
}
