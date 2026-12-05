import test from 'node:test';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { readPostsInPage } from '../src/linkedin.js';
import { toLead } from '../src/extract.js';

const HTML = `<div class="feed-shared-update-v2" data-urn="urn:li:activity:7400000000000000001">
  <div class="update-components-actor">
    <a href="https://www.linkedin.com/in/jane-doe-123?mini=true">
      <span class="update-components-actor__title"><span aria-hidden="true">Jane Doe</span></span></a>
    <span class="update-components-actor__description">Sr. Technical Recruiter at Nova IT</span>
    <span class="update-components-actor__sub-description">3h • Edited</span>
  </div>
  <div class="update-components-text">Urgent: Java Full Stack Developer, C2C, Remote - USA.
  Share profiles: <a href="mailto:jane@itfirm.test">email me</a></div>
</div>`;

test('reads a post card', async () => {
  const b = await chromium.launch();
  const p = await b.newPage();
  await p.setContent(HTML);
  const [post] = await p.evaluate(readPostsInPage);
  await b.close();
  assert.equal(post.author, 'Jane Doe');
  assert.equal(post.profileUrl, 'https://www.linkedin.com/in/jane-doe-123');
  assert.equal(post.postUrl, 'https://www.linkedin.com/feed/update/urn:li:activity:7400000000000000001/');
  assert.equal(post.postedAgo, '3h');
  const lead = toLead(post);
  assert.deepEqual(lead.emails, ['jane@itfirm.test']);
  assert.equal(lead.headline, 'Sr. Technical Recruiter at Nova IT');
});

// New layout: hashed classes, no data-urn on the card, icon-only Like buttons.
const NEW_HTML = `<main><div class="x1a"><div class="q9z">
  <a href="https://www.linkedin.com/in/neel-war/"><span>Neel war</span></a>
  <p>Sr. Delivery Manager- Sales &amp; Recruitment, US IT Staffing at IT America Inc</p><p>9h •</p>
  <p>Immediate role !! Java Developer, C2C, Houston, TX. Send resume: neel@staffingfirm.test</p>
  <a href="/feed/update/urn:li:activity:7400000000000000009/">link</a>
  <button aria-label="React Like"></button><button aria-label="Comment"></button>
</div><div class="q9z">
  <a href="https://www.linkedin.com/company/ams/"><span>AMS Informatics</span></a>
  <p>6h •</p><p>C2C opportunities across the… <button>…more</button></p>
  <button aria-label="React Like"></button>
</div></div></main>`;

test('falls back to Like buttons on the new layout', async () => {
  const b = await chromium.launch();
  const p = await b.newPage();
  await p.setContent(NEW_HTML);
  const posts = await p.evaluate(readPostsInPage);
  await b.close();
  assert.equal(posts.length, 2);
  assert.equal(posts[0].author, 'Neel war');
  assert.equal(posts[0].postedAgo, '9h');
  assert.equal(posts[0].postUrl, 'https://www.linkedin.com/feed/update/urn:li:activity:7400000000000000009/');
  const lead = toLead(posts[0]);
  assert.deepEqual(lead.emails, ['neel@staffingfirm.test']);
  assert.equal(toLead(posts[1]), null);
});

// 2025+ search layout: role=listitem cards, encoded URN in a group link, author in the menu label.
const LIST_HTML = `<main><div role="list">
<div role="listitem"><div>Feed post</div>
  <a href="https://www.linkedin.com/groups/1/?highlightedUpdateUrn=urn%3Ali%3Aactivity%3A7534856438079389696">Java Group</a>
  <div><a href="https://www.linkedin.com/in/test-rec/">Test Rec Premium</a></div><div>3h •</div>
  <p>Java Developer W2, Austin, TX. Email <a href="mailto:rec@staffco.com">rec@staffco.com</a></p>
  <button aria-label="Open control menu for post by Test Rec"></button>
  <button aria-label="Reaction button state: no reaction"></button><button aria-label="Comment"></button>
</div></div></main>`;

test('reads the listitem search layout', async () => {
  const b = await chromium.launch();
  const p = await b.newPage();
  await p.setContent(LIST_HTML);
  const [post] = await p.evaluate(readPostsInPage);
  await b.close();
  assert.equal(post.author, 'Test Rec');
  assert.equal(post.postUrl, 'https://www.linkedin.com/feed/update/urn:li:activity:7534856438079389696/');
  assert.equal(post.postedAgo, '3h');
  assert.deepEqual(toLead(post).emails, ['rec@staffco.com']);
});
