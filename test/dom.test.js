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
