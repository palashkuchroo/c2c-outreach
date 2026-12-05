import test from 'node:test';
import assert from 'node:assert/strict';
import { findEmails, isUS, toLead, tagsFor, guessRole, firstName } from '../src/extract.js';

const US_POST = `Hiring: Senior Java Developer (C2C / W2) - Dallas, TX (Hybrid)
Spring Boot, Microservices, AWS. USC/GC/H1B ok.
Send resumes to John.Smith@AcmeStaffing.com or call (469) 555-0182.`;
const INDIA_POST = `Java Developer Full-Time, Bangalore. 12 LPA. Mail hr@techfirm.co.in`;

test('finds plain and hidden emails', () => {
  assert.deepEqual(findEmails('mail a.b@x.io, or c [at] corp [dot] com.'), ['a.b@x.io', 'c@corp.com']);
  assert.deepEqual(findEmails('logo@2x.png test@example.com'), []);
});
test('US vs non-US', () => {
  assert.equal(isUS(US_POST), true);
  assert.equal(isUS(INDIA_POST), false);
});
test('tags, role, name', () => {
  assert.deepEqual(tagsFor(US_POST), ['C2C', 'W2']);
  assert.equal(guessRole(US_POST), 'Senior Java Developer');
  assert.equal(firstName('PRIYA S. 🇺🇸'), 'Priya');
});
test('toLead keeps only US java posts with email', () => {
  const lead = toLead({ text: US_POST, author: 'John Smith', postUrl: 'u1' });
  assert.equal(lead.emails[0], 'john.smith@acmestaffing.com');
  assert.equal(toLead({ text: INDIA_POST }), null);
  assert.equal(toLead({ text: 'Java C2C Dallas, TX no email' }), null);
  assert.equal(toLead({ text: 'Python dev C2C Dallas, TX a@b.com' }), null);
});
