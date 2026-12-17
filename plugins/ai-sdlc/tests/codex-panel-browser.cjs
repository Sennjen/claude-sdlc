// Real HTTP polling in a temporary project. No client profile or external network needed.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

async function main() {
  const [url, root] = process.argv.slice(2);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({colorScheme: 'dark', viewport: {width: 320, height: 720}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      if (!request.url().startsWith(url) || request.method() !== 'GET') errors.push(request.url());
    });
    await page.goto(url);
    await page.locator('h1').waitFor();
    assert.equal(await page.locator('h1').innerText(), 'feat-a');
    assert.equal(await page.locator('[aria-current]').innerText(), 'Build');
    assert.equal(await page.locator('.badge.good').innerText(), 'Увімкнено');
    await page.locator('#plugin summary').click();
    assert.match(await page.locator('#plugin dl').innerText(), /Stop/);
    for (const width of [320, 736]) {
      await page.setViewportSize({width, height: 720});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    }
    await page.emulateMedia({ colorScheme: 'light' });
    // The next poll must reflect a real edit without a click or page navigation.
    fs.writeFileSync(path.join(root, 'docs/sdlc/feat-a/plan.md'), '# Changed plan\n');
    await page.waitForFunction(() => document.querySelector('[aria-current]')?.innerText === 'Plan',
      null, {timeout: 10000});
    assert.match(await page.locator('.files').innerText(), /застаріло/);
    assert.match(await page.locator('.checks').innerText(), /заборонено/);
    assert.equal(await page.locator('#plugin').evaluate(el => el.open), true);
    await page.route('**/state', route => route.abort());
    await page.locator('footer button').click();
    await page.getByText('Зв’язок втрачено').waitFor();
    assert.equal(await page.locator('.good').count(), 0);
    await page.unroute('**/state');
    await page.locator('footer button').click();
    await page.locator('.badge.good').waitFor();
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
