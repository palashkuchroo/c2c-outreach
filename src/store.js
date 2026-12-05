import fs from 'node:fs';
import path from 'node:path';

const DATA = path.resolve('data');
fs.mkdirSync(DATA, { recursive: true });

const file = (n) => path.join(DATA, n);

function readJSON(name, fallback) {
  try { return JSON.parse(fs.readFileSync(file(name), 'utf8')); } catch { return fallback; }
}
function writeJSON(name, value) {
  fs.writeFileSync(file(name), JSON.stringify(value, null, 2));
}

export function loadLeads() { return readJSON('leads.json', []); }

// Merge by post URL (or first email when URL is missing). Returns count of new leads.
export function saveLeads(newLeads) {
  const all = loadLeads();
  const key = (l) => l.postUrl || l.emails[0];
  const seen = new Set(all.map(key));
  let added = 0;
  for (const l of newLeads) {
    if (seen.has(key(l))) continue;
    seen.add(key(l));
    all.push(l);
    added++;
  }
  writeJSON('leads.json', all);
  writeCSV(all);
  return added;
}

function csvCell(v) {
  const s = Array.isArray(v) ? v.join('; ') : String(v ?? '');
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function writeCSV(leads) {
  const cols = ['foundAt', 'name', 'headline', 'emails', 'phones', 'role', 'tags', 'keyword', 'postedAgo', 'usScore', 'profileUrl', 'postUrl'];
  const rows = [cols.join(','), ...leads.map((l) => cols.map((c) => csvCell(l[c])).join(','))];
  fs.writeFileSync(file('leads.csv'), rows.join('\n'));
}

export function loadSent() { return readJSON('sent.json', {}); }
export function markSent(email, info) {
  const sent = loadSent();
  sent[email] = { ...info, at: new Date().toISOString() };
  writeJSON('sent.json', sent);
}

// One email per line. Anyone who replied "remove" goes here.
export function loadSuppress() {
  try {
    return new Set(fs.readFileSync(file('suppress.txt'), 'utf8').split(/\r?\n/).map((s) => s.trim().toLowerCase()).filter(Boolean));
  } catch { return new Set(); }
}
