// Pure text helpers: no browser, no network. Easy to test.

const EMAIL_RE = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
// "john [at] acme [dot] com", "john(at)acme.com"
const OBFUSCATED_RE = /([A-Za-z0-9._%+-]+)\s*[\[(]\s*at\s*[\])]\s*([A-Za-z0-9-]+(?:\s*(?:[\[(]\s*dot\s*[\])]|\.)\s*[A-Za-z0-9-]+)+)/gi;
const US_PHONE_RE = /(?:\+?1[\s.-]?)?\(?\b[2-9]\d{2}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b/g;

const JUNK_EMAIL = /(example\.com|domain\.com|email\.com|xyz\.com|\.png$|\.jpg$|\.gif$|noreply|no-reply)/i;

const US_STATES = [
  'Alabama','Alaska','Arizona','Arkansas','California','Colorado','Connecticut','Delaware','Florida','Georgia',
  'Hawaii','Idaho','Illinois','Indiana','Iowa','Kansas','Kentucky','Louisiana','Maine','Maryland','Massachusetts',
  'Michigan','Minnesota','Mississippi','Missouri','Montana','Nebraska','Nevada','New Hampshire','New Jersey',
  'New Mexico','New York','North Carolina','North Dakota','Ohio','Oklahoma','Oregon','Pennsylvania','Rhode Island',
  'South Carolina','South Dakota','Tennessee','Texas','Utah','Vermont','Virginia','Washington','West Virginia',
  'Wisconsin','Wyoming',
];
const STATE_CODES = 'AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC';

const US_SIGNALS = [
  [/\b(USA|U\.S\.A?\.?|United States)\b/, 3],
  [/\bRemote\s*[-–(]?\s*(US|USA)\b/i, 3],
  [new RegExp(`\\b(${US_STATES.join('|')})\\b`), 2],
  [new RegExp(`,\\s*(${STATE_CODES})\\b`), 2],          // "Dallas, TX"
  [/\b(USC|US Citizens?|Green Card|GC[- ]EAD|H1-?B|H-1B|OPT|CPT|EAD|TN Visa)\b/i, 2],
  [/\b(C2C|Corp[- ]to[- ]Corp|W-?2|1099)\b/i, 1],     // US-only contract terms
  [/\b(EST|CST|PST|MST)\b/, 1],
];
const NON_US_SIGNALS = [
  /\b(LPA|INR|₹|lakhs?|CTC)\b/i,
  /\b(Bangalore|Bengaluru|Hyderabad|Pune|Chennai|Noida|Gurgaon|Gurugram|Mumbai|Kolkata)\b/i,
  /\b(UK|London|Canada|Toronto|Dubai|UAE|Singapore|Germany|Australia)\b/,
];

const TAGS = [
  ['C2C', /\b(C2C|Corp[- ]to[- ]Corp)\b/i],
  ['W2', /\bW-?2\b/i],
  ['Full-Time', /\b(Full[- ]?Time|FTE|Permanent)\b/i],
  ['Bench Sales', /\bbench\b/i],
  ['Hotlist', /\bhot\s?list\b/i],
];

export function findEmails(text = '') {
  const out = new Set();
  for (const m of text.match(EMAIL_RE) || []) out.add(m.replace(/[.,;:]+$/, '').toLowerCase());
  for (const m of text.matchAll(OBFUSCATED_RE)) {
    const domain = m[2].replace(/\s*[\[(]\s*dot\s*[\])]\s*/gi, '.').replace(/\s+/g, '');
    out.add(`${m[1]}@${domain}`.toLowerCase());
  }
  return [...out].filter((e) => !JUNK_EMAIL.test(e));
}

export function findPhones(text = '') {
  return [...new Set((text.match(US_PHONE_RE) || []).map((p) => p.trim()))];
}

// Score > 0 and no strong non-US signal = treat as US.
export function usScore(text = '') {
  let score = 0;
  for (const [re, w] of US_SIGNALS) if (re.test(text)) score += w;
  for (const re of NON_US_SIGNALS) if (re.test(text)) score -= 3;
  return score;
}

export function isUS(text, phones = findPhones(text)) {
  return usScore(text) + (phones.length ? 1 : 0) >= 2;
}

export function tagsFor(text = '') {
  return TAGS.filter(([, re]) => re.test(text)).map(([t]) => t);
}

export function isJavaRelevant(text = '') {
  return /\bjava\b/i.test(text) || /\b(spring\s?boot|j2ee|microservices)\b/i.test(text);
}

// First line that looks like a job title, for the mail subject.
export function guessRole(text = '') {
  const m = text.match(/\b((?:Sr\.?|Senior|Lead|Principal|Full[- ]Stack)?\s*Java[\w /+-]{0,40}?(?:Developer|Engineer|Architect|Lead))\b/i);
  return m ? m[1].replace(/\s+/g, ' ').trim() : 'Java Developer';
}

export function firstName(fullName = '') {
  const n = fullName.replace(/[^\p{L}\s'-]/gu, ' ').trim().split(/\s+/)[0];
  return n ? n[0].toUpperCase() + n.slice(1).toLowerCase() : 'there';
}

// Turn one raw post into a lead, or null if it fails the filters.
export function toLead(post) {
  const text = post.text || '';
  const emails = findEmails(text);
  const phones = findPhones(text);
  if (!emails.length) return null;
  if (!isJavaRelevant(text)) return null;
  if (!isUS(text, phones)) return null;
  return {
    name: post.author || '',
    headline: post.headline || '',
    profileUrl: post.profileUrl || '',
    postUrl: post.postUrl || '',
    postedAgo: post.postedAgo || '',
    keyword: post.keyword || '',
    emails,
    phones,
    tags: tagsFor(text),
    role: guessRole(text),
    usScore: usScore(text),
    text: text.slice(0, 1500),
    foundAt: new Date().toISOString(),
  };
}
