// Local synthetic accounts and intercepted API responses. No external services.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const root = __dirname;
  const fixture = JSON.parse(execFileSync(path.join(root, '.venv/Scripts/python.exe'), ['-c', `
import json
from test_platform_admin import PlatformAdminTests
t=PlatformAdminTests('test_formal_work_ocr_and_activity_without_trial_scoring')
t.setUp()
try:
    t.test_formal_work_ocr_and_activity_without_trial_scoring()
    print(json.dumps(dict(html=t.admin.get('/admin').get_data(as_text=True),
        overview=t.admin.get('/api/admin/overview').json,
        teachers=t.admin.get('/api/admin/teachers').json,
        ai=t.admin.get('/api/admin/ai-settings').json,
        ocr=t.admin.get('/api/admin/ocr-settings').json)))
finally:
    t.doCleanups()
`], {cwd:root, encoding:'utf8', env:{...process.env, PYTHONIOENCODING:'utf-8'}}));
  const browser = await chromium.launch({channel:'msedge', headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1440, height:1100}});
    const errors = [], unexpected = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url()), p = url.pathname;
      if (url.hostname !== 'admin.test' || req.method() !== 'GET') {
        unexpected.push(req.method() + ' ' + req.url());
        return route.abort();
      }
      const data = {
        '/api/admin/overview':fixture.overview,
        '/api/admin/teachers':fixture.teachers,
        '/api/admin/feedback':{items:[]},
        '/api/admin/ai-settings':fixture.ai,
        '/api/admin/ocr-settings':fixture.ocr,
      }[p];
      if (data) return route.fulfill({json:data});
      if (p === '/admin') return route.fulfill({contentType:'text/html', body:fixture.html});
      if (p.startsWith('/static/')) return route.fulfill({path:path.join(root, p)});
      if (p === '/favicon.ico') return route.fulfill({status:204, body:''});
      unexpected.push(p);
      return route.abort();
    });
    await page.goto('https://admin.test/admin');
    await page.locator('#admin-kpi-grid').getByText('正式作业已收答卷', {exact:true}).waitFor();
    const cards = page.locator('#admin-kpi-grid');
    assert.match(await cards.innerText(), /3 份/);
    assert.match(await cards.innerText(), /费用未统计/);
    assert.doesNotMatch(await cards.innerText(), /¥0\.0000/);
    await page.getByRole('tab', {name:'老师使用情况与抽查'}).click();
    const teacher = page.locator('#admin-teachers-tbody tr').filter({hasText:'张老师'});
    assert.match(await teacher.innerText(), /3 份正式答卷/);
    assert.match(await teacher.innerText(), /语法 3/);
    assert.match(await teacher.innerText(), /OCR 记录 6/);
    assert.doesNotMatch(await teacher.innerText(), /¥0\.0000/);
    const outputs = path.join(root, 'outputs');
    fs.mkdirSync(outputs, {recursive:true});
    await page.screenshot({path:path.join(outputs, 'admin-usage-desktop.png'), fullPage:true});
    await page.setViewportSize({width:390, height:844});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({path:path.join(outputs, 'admin-usage-mobile.png'), fullPage:true});
    // A partial estimate must keep its scope and missing records visible.
    fixture.overview.estimated_cost_rmb = 0.1234;
    fixture.overview.usage_records = 3;
    fixture.overview.priced_calls = 1;
    fixture.overview.unpriced_calls = 2;
    await page.getByRole('button', {name:'刷新', exact:true}).filter({visible:true}).click();
    await page.getByText('¥0.1234', {exact:true}).waitFor();
    assert.match(await cards.innerText(), /已估算 1 条 · 未估算 2 条/);
    assert.deepEqual(errors, []);
    assert.deepEqual(unexpected, []);
    console.log('PASS admin usage UI, desktop and mobile, unknown costs and partial estimates, no external requests');
  } finally {
    await browser.close();
  }
})().catch(e => {console.error(e); process.exitCode = 1;});
