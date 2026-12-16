// Run with an existing Playwright installation; all credit belongs to a disposable test quiz.
const { chromium } = require(process.env.QUIZ_TEST_BROWSER_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const skill = path.join(__dirname, '../skills/pr-comprehension-quiz');
const delay = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));

(async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'quiz-auto-feedback-'));
  fs.copyFileSync(path.join(skill, 'assets/quiz.example.json'), path.join(directory, 'quiz.json'));
  fs.cpSync(path.join(skill, 'assets/illustrations'), path.join(directory, 'assets'), { recursive: true });
  const server = spawn('python3', [path.join(skill, 'scripts/server.py'),
    '--quiz', path.join(directory, 'quiz.json')], { stdio: ['ignore', 'pipe', 'pipe'] });
  let logs = '';
  server.stdout.on('data', chunk => { logs += chunk; });
  server.stderr.on('data', chunk => { logs += chunk; });
  let browser, release;
  try {
    let origin;
    const deadline = Date.now() + 5000;
    let startupError;
    while (true) {
      origin = logs.match(/Quiz ready at (http:\/\/localhost:\d+)\//)?.[1];
      try { if (origin && (await fetch(origin + '/status')).ok) break; } catch (error) { startupError = error.message; }
      if (Date.now() > deadline) throw new Error('Test runner did not start: ' + logs + startupError);
      await delay(25);
    }
    assert(Number(new URL(origin).port) >= 18400 && Number(new URL(origin).port) <= 18499);
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(origin);
    await page.locator('form.question').last().waitFor();
    assert.equal(await page.locator('button[type="submit"]').count(), 0);
    const choose = async (index, answer) => {
      const form = page.locator('form.question').nth(index);
      await form.locator('input[value="' + answer + '"]').check();
      await form.locator('.feedback').waitFor({ state: 'visible' });
      return form;
    };

    // A deferred response must block other selections and duplicate submissions.
    const blocked = new Promise(resolve => { release = resolve; });
    let began;
    const started = new Promise(resolve => { began = resolve; });
    let requests = 0;
    await page.route('**/submit', async route => { requests += 1; began(); await blocked; await route.continue(); });
    const first = page.locator('form.question').first();
    await first.locator('input[value="0"]').check();
    await page.waitForFunction(() => document.querySelectorAll('input[type="radio"]:disabled').length === 9);
    await started;
    await first.locator('input[value="0"]').dispatchEvent('change');
    assert.equal(requests, 1);
    assert.equal(await first.getAttribute('aria-busy'), 'true');
    release();
    await first.locator('.feedback').waitFor({ state: 'visible' });
    assert.equal(await first.locator('.feedback.incorrect').count(), 0);
    await page.unroute('**/submit');

    // A failed check must let the user choose that same answer again.
    let fail = true;
    await page.route('**/submit', async route => {
      if (fail) { fail = false; await route.fulfill({ status: 503, json: { error: 'Temporary check failure.' } }); }
      else await route.continue();
    });
    const second = page.locator('form.question').nth(1);
    await second.locator('input[value="1"]').check();
    await second.locator('.error').filter({ hasText: 'Temporary check failure.' }).waitFor();
    assert.equal(await second.locator('input:checked').count(), 0);
    assert.equal(await first.locator('input:disabled').count(), 3);
    await choose(1, 1);
    await page.unroute('**/submit');
    await choose(2, 0);
    assert.equal(await page.locator('.feedback.incorrect').count(), 1);
    assert.equal(await page.locator('.feedback details[open]').count(), 1);
    await page.getByRole('button', { name: 'Retry missed questions', exact: true }).click();
    await page.waitForFunction(() => document.querySelectorAll('form.question').length === 1);
    const retry = page.locator('form.question input[value="0"]');
    await retry.focus();
    await page.keyboard.press('Space');
    await page.locator('#complete-panel').waitFor({ state: 'visible' });
    const saved = fs.readFileSync(path.join(directory, 'result.json'), 'utf8');
    assert.equal(JSON.parse(saved).completed, true);

    await page.getByRole('link', { name: 'Take again for practice', exact: true }).click();
    await page.locator('form.question').last().waitFor();
    await choose(0, 0);
    await choose(1, 0);
    await choose(2, 2);
    assert.equal(await page.locator('#progress-label').innerText(), 'Practice: 2 of 3 correct');
    assert.equal(fs.readFileSync(path.join(directory, 'result.json'), 'utf8'), saved);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(errors, []);
    console.log('Browser checks passed: automatic feedback, serialized selections, retry after failure, keyboard retry, and isolated practice.');
  } finally {
    release?.();
    await browser?.close();
    if (server.exitCode === null && server.signalCode === null) {
      const closed = once(server, 'close');
      server.kill('SIGTERM');
      await closed;
    }
    fs.rmSync(directory, { recursive: true, force: true });
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
