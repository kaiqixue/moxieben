'use strict';
// Real persisted synthetic DTOs; GET-only overrides cover missing/invalid data.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE);
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const home=process.env.RADAR_HOME,base=process.env.RADAR_BASE||'http://127.0.0.1:54919';
const login=JSON.parse(fs.readFileSync(path.join(home,'../continuity-candidate/synthetic-login.json'),'utf8'));
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1050}});
  const errors=[],checks=[];let scoringRequests=0,override=null;
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url());
    if(url.origin!==base)return route.abort();
    if(url.pathname.startsWith('/api/')&&req.method()!=='GET'){
      scoringRequests++;return route.abort();
    }
    if(override&&url.pathname==='/api/practice/1'){
      const response=await route.fetch(),dto=await response.json();override(dto);
      return route.fulfill({response,json:dto});
    }
    return route.continue();
  });
  async function open(id=1){await page.goto(base+'/practice?id='+id);await page.locator('#practice-answer').waitFor();await page.locator('#practice-result[aria-busy=false]').waitFor();}
  async function ratios(expected){
    const values=await page.locator('.practice-radar [data-ratio]').evaluateAll(es=>es.map(e=>Number(e.dataset.ratio)));
    assert.deepEqual(values,expected);assert.equal(await page.locator('.practice-radar svg[role=img] > title').count(),1);
  }
  try{
    await page.goto(base+'/teacher/login?next=/practice%3Fid%3D1');
    await page.locator('[name=email]').fill(login.email);await page.locator('[name=password]').fill(login.password);
    await page.locator('[type=submit]').click();await page.waitForURL(base+'/practice?id=1');
    await page.locator('.practice-radar svg').waitFor();await ratios([70,100,100]);checks.push('22/25: 7/10,10/10,5/5 normalized to 70/100/100');
    assert(await page.locator('#practice-result').evaluate(el=>{
      const ordered=[el.querySelector('.practice-score'),el.querySelector('.practice-result'),el.querySelector('.practice-radar'),el.querySelector('.practice-point-scores'),el.querySelector('.practice-guidance')];
      return ordered.every(Boolean)&&ordered.slice(1).every((e,i)=>Boolean(ordered[i].compareDocumentPosition(e)&Node.DOCUMENT_POSITION_FOLLOWING));
    }));checks.push('Teacher flow: total, overall feedback, radar, reasons, priority improvement');
    await page.reload();await page.locator('.practice-radar svg').waitFor();await ratios([70,100,100]);checks.push('Refresh preserves saved result, no scoring request');
    await page.locator('.practice-radar').screenshot({path:path.join(home,'radar-desktop.png')});
    await page.screenshot({path:path.join(home,'page-desktop.png'),fullPage:true});
    await open(2);await ratios([100,100,100]);checks.push('Full score');
    await open(10);await ratios([60,50,100]);checks.push('Weaker essay uses actual components');
    override=d=>{d.projection.component_scores_cents.content=0;d.projection.suggested_score_cents=1500;};
    await open();await ratios([0,100,100]);checks.push('Real zero is a plotted zero');
    for(const [label,change] of [
      ['missing',d=>delete d.projection.component_scores_cents.language],
      ['null',d=>d.projection.component_scores_cents.language=null],
      ['stale',d=>d.projection.applicability='stale'],
      ['over budget',d=>d.projection.component_scores_cents.content=1001],
      ['zero budget',d=>d.projection.scoring_dimensions.content=0],
      ['missing budget',d=>delete d.projection.scoring_dimensions.content],
    ]){
      override=change;await open();await page.locator('.practice-radar-empty').waitFor();
      assert.equal(await page.locator('.practice-radar svg').count(),0);checks.push(label+' does not fabricate a polygon');
    }
    override=null;await open(3);assert.equal(await page.locator('.practice-radar').count(),0);checks.push('Translation has no essay radar');
    await open(1);await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await ratios([70,100,100]);await page.locator('.practice-radar').screenshot({path:path.join(home,'radar-mobile.png')});checks.push('390px has no horizontal overflow');
    const dto=await (await page.request.get(base+'/api/practice/1')).json();
    assert.equal(dto.projection.teacher_final_score_cents,null);assert.equal(scoringRequests,0);assert.deepEqual(errors,[]);
    checks.push('Teacher final stays null; zero grading/OCR/model requests; no JS errors');
    fs.writeFileSync(path.join(home,'browser-results.json'),JSON.stringify({passed:true,checks,scoringRequests,errors},null,2));
    console.log(JSON.stringify({passed:true,checks:checks.length,scoringRequests,errors}));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
