// Browser checks for the installation guide and back/forward session gate.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const renderIndex = require('./render_index.cjs');

(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true});
  try {
    const origin = 'http://localhost:55435';
    const root = path.resolve(__dirname,'..');
    const template = renderIndex();
    // The regular isolated HTML fixture has authentication disabled.
    const html = template.replace('</head>',
      '<meta name="capture-owner" content="teacher-1"><meta name="teacher-login" content="/teacher/login"></head>')
      .replace('</body>', '<dialog id="teacher-session-curtain"><p id="teacher-session-message"></p><button id="teacher-session-retry" hidden>重新核对</button></dialog></body>');
    for (const [device, userAgent, guide] of [
      ['iPhone','Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari/604.1','添加到主屏幕'],
      ['Android','Mozilla/5.0 (Linux; Android 14) Chrome/131.0.0.0 Mobile Safari/537.36','安装应用'],
      ['WeChat','Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) MicroMessenger/8.0','点微信右上角']
    ]) {
      const context = await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,userAgent});
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror',error=>errors.push(error.message));
      let status = 200, requests = 0;
      await context.route('**/*', async route => {
        const url = new URL(route.request().url());
        if(url.origin!==origin)return route.abort();
        const p = url.pathname;
        if(p==='/api/teacher-session'){
          requests++;
          assert.equal(route.request().headers()['x-csrf-token'],'test');
          return route.fulfill({status,json:{owner:'teacher-1',same_session:status===200}});
        }
        if(p==='/api/assignments/1')return route.fulfill({json:{id:1,task_id:1,class_id:1,class_name:'合成测试班',task_name:'手机入口验收',students:[],counts:{}}});
        if(p==='/api/assignments/1/attention')return route.fulfill({json:{items:[],summary:{}}});
        if(p==='/api/assignments/1/grading-jobs')return route.fulfill({json:{job:null}});
        if(p==='/api/assignments/1/photos')return route.fulfill({json:{photos:[],summary:{}}});
        if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),
          contentType:p.endsWith('.js')?'text/javascript':p.endsWith('.webmanifest')?'application/manifest+json':undefined});
        if(p==='/teacher/login')return route.fulfill({contentType:'text/html',body:'<h1>教师登录</h1>'});
        if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:p}});
        return route.fulfill({contentType:'text/html',body:html});
      });
      await page.goto(origin+'/assignments/1?tab=upload');
      const manifest = await page.evaluate(async ()=>{
        const href=document.querySelector('link[rel=manifest]').href;
        return fetch(href).then(r=>r.json());
      });
      assert.equal(manifest.display,'standalone');
      assert.equal(manifest.start_url,'/');
      assert.deepEqual(manifest.icons.map(icon=>icon.sizes),['192x192','512x512']);
      await page.locator('main [data-pwa-install]').click();
      const dialog = page.locator('#pwa-install-dialog');
      await dialog.waitFor({state:'visible'});
      assert.ok((await dialog.textContent()).includes(guide));
      if(process.env.PWA_SCREENSHOT && device==='iPhone')await page.screenshot({path:process.env.PWA_SCREENSHOT});
      await dialog.getByRole('button',{name:'知道了'}).click();
      if(device==='iPhone'){
        await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));
        await page.locator('main').waitFor({state:'hidden'});
        await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true})));
        await page.locator('main').waitFor({state:'visible'});
        assert.equal(requests,1);
        status=401;
        await page.evaluate(()=>{
          window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));
          window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));
        });
        await page.waitForURL('**/teacher/login?**');
        assert.equal(new URL(page.url()).searchParams.get('next'),'/assignments/1?tab=upload');
      }
      assert.deepEqual(errors,[]);
      await context.close();
    }
    console.log('PASS: device-specific installation guides, standalone manifest, BFCache revalidation and redirect to the original assignment after login.');
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
