// Synthetic camera and receipt server. Uses the browser's real IndexedDB.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const renderIndex = require('./render_index.cjs');

(async () => {
  const browser = await chromium.launch({channel:'msedge',headless:true});
  try {
    const context = await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    const origin = 'http://localhost:55433';
    const url = origin + '/assignments/1?tab=upload';
    const routePath = '/api/assignments/1';
    const assignment = {id:1, task_id:1, class_id:1, class_name:'合成测试班', task_name:'连拍验收',
      students:[], counts:{}, total_points:2};
    const receipts = new Map(), posts = [], errors = [];
    let owner = 'teacher-1', disconnected = false, loseReceipt = false, expired = false, listingCount = 0;
    let assetVersion = 'before-update';
    await context.addInitScript(() => {
      if(!navigator.mediaDevices)return;
      navigator.mediaDevices.getUserMedia = async () => {
        const canvas = document.createElement('canvas');
        canvas.width = 80; canvas.height = 100;
        const paint = canvas.getContext('2d'), stream = canvas.captureStream(20), track = stream.getTracks()[0];
        let frame = 0;
        const draw = () => {
          if(track.readyState==='ended')return;
          paint.fillStyle = '#eee';paint.fillRect(0,0,80,100);
          paint.fillStyle = '#234';paint.fillText(String(frame++),10,40);
          requestAnimationFrame(draw);
        };
        draw();
        return stream;
      };
      const put = IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function(value,key) {
        if(window.rejectCaptureWrite && this.name==='queues')throw new DOMException('Synthetic quota','QuotaExceededError');
        return put.call(this,value,key);
      };
    });
    await context.route('**/*', async route => {
      const request = route.request(), address = new URL(request.url()), p = address.pathname;
      if(address.origin!==origin)return route.abort();
      if(p.startsWith('/api/')&&disconnected)return route.abort();
      if(p===routePath)return route.fulfill({json:assignment});
      if(p===routePath+'/attention')return route.fulfill({json:{summary:{},items:[]}});
      if(p===routePath+'/grading-jobs')return route.fulfill({json:{job:null}});
      if(p===routePath+'/photos'){
        if(expired)return route.fulfill({status:401,json:{error:'请先登录。'}});
        if(request.method()==='GET'){
          listingCount++;
          return route.fulfill({json:{photos:[...receipts.values()].filter(photo=>photo.owner===owner),summary:{}}});
        }
        const form = request.postDataBuffer().toString('latin1');
        const field = name => new RegExp('name="' + name + '"\\r\\n\\r\\n([^\\r]+)').exec(form)?.[1];
        const upload_id = field('upload_id'), capture_id = field('capture_id'), parent = field('append_to_upload_id');
        assert.match(upload_id,/^[0-9a-f]{32}$/);
        assert.match(capture_id,/^[0-9a-f]{32}$/);
        posts.push({upload_id,parent,owner});
        const saved = receipts.get(upload_id);
        const photo = saved || {id:receipts.size+1, upload_id, owner, status:'uploaded', answer_layout:'inline',
          match_details:{capture:{id:capture_id,closed:false,append_to:parent?receipts.get(parent).id:undefined}}};
        receipts.set(upload_id,photo);
        if(loseReceipt){loseReceipt=false;return route.abort();}
        return route.fulfill({status:saved?200:201,json:photo});
      }
      if(p.startsWith(routePath+'/captures/')){
        const id = p.split('/').at(-2);
        const photos = [...receipts.values()].filter(photo=>photo.owner===owner&&photo.match_details.capture.id===id);
        assert.equal(photos.length, request.postDataJSON().photo_count);
        photos.forEach(photo=>{photo.match_details.capture.closed=true;});
        return route.fulfill({json:{capture_id:id,closed:true,photos:photos.length}});
      }
      if(p.startsWith('/static/'))return route.fulfill({path:path.join(__dirname,'..',p),
        contentType:p.endsWith('.js')?'text/javascript':'text/css'});
      if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:p}});
      return route.fulfill({contentType:'text/html',
        body:renderIndex().replace('/static/workspace.js',`/static/workspace.js?v=${assetVersion}`)
          .replace('</head>',`<meta name="capture-owner" content="${owner}"></head>`)});
    });
    const nextPage = async () => {
      const page = await context.newPage();
      page.on('pageerror',error=>errors.push(error.message));
      await page.goto(url);
      return page;
    };
    let page = await nextPage();
    const button = action => page.locator('[data-capture='+action+']');
    const status = value => page.waitForFunction(value=>document.querySelector('#capture-progress')?.textContent.includes(value),value);
    const wait = async predicate => {
      for(let i=0;i<150;i++){if(predicate())return;await new Promise(resolve=>setTimeout(resolve,50));}
      throw new Error('Timed out waiting for capture requests');
    };
    const setOffline = async offline => {
      disconnected=offline;
      await context.setOffline(offline);
      await page.waitForFunction(offline=>navigator.onLine!==offline,offline);
    };
    const records = () => page.evaluate(()=>new Promise((resolve,reject)=>{
      const open=indexedDB.open('assignment-capture',1);
      open.onsuccess=()=>{
        const db=open.result,read=db.transaction('queues').objectStore('queues').getAll();
        read.onsuccess=()=>{resolve(read.result.map(record=>record.entries.map(entry=>!!entry.blob)));db.close();};
        read.onerror=()=>reject(read.error);
      };
      open.onerror=()=>reject(open.error);
    }));

    await button('open').click();
    for(let count=1;count<=38;count++){
      await button('shot').click();
      await status('已上传 '+count+' 张');
    }
    loseReceipt=true;
    await button('shot').click();
    await button('retry').waitFor({state:'visible'});
    await setOffline(true);
    await button('shot').click();
    await button('shot').click();
    await status('已暂存 3 张');
    assert.equal(receipts.size,39);
    assert.equal((await records()).flat().filter(Boolean).length,3);
    assetVersion = 'after-update';
    assert.match(await page.locator('script[src*="workspace.js"]').getAttribute('src'), /before-update$/);
    await page.close();
    disconnected=false;
    await context.setOffline(false);
    const readsBefore = listingCount;
    page=await nextPage();
    assert.match(await page.locator('script[src*="workspace.js"]').getAttribute('src'), /after-update$/);
    await wait(()=>receipts.size===41);
    await button('open').click();
    await status('已上传 41 张');
    assert.ok(listingCount>readsBefore);
    assert.equal(posts.length,41,'the server already had photo 39 and should not receive another POST');
    assert.equal(new Set(posts.map(p=>p.upload_id)).size,41);
    assert.equal((await records()).flat().filter(Boolean).length,0);
    await button('finish').click();
    await page.locator('#capture-dialog').waitFor({state:'hidden'});
    assert.deepEqual(await records(),[]);

    await button('open').click();
    await setOffline(true);
    await page.evaluate(()=>{window.rejectCaptureWrite=true;});
    await button('shot').click();
    await page.waitForFunction(()=>document.querySelector('#capture-error').textContent.includes('未暂存'));
    await status('已拍 0 张');
    assert.deepEqual(await records(),[]);
    await page.evaluate(()=>{window.rejectCaptureWrite=false;});
    await button('shot').click();
    await button('append').click();
    await status('已暂存 2 张');
    expired=true;
    await setOffline(false);
    await page.waitForFunction(()=>document.querySelector('#capture-result').textContent.includes('登录状态已变化'));
    assert.equal(posts.length,41);
    assert.equal((await records()).flat().filter(Boolean).length,2);

    owner='teacher-2';expired=false;
    const oldPage=page;
    page=await nextPage();
    await button('open').click();
    await status('已拍 0 张');
    assert.equal(posts.length,41);
    await page.close();
    await oldPage.close();
    owner='teacher-1';
    page=await nextPage();
    await wait(()=>posts.length===43);
    await button('open').click();
    await status('已上传 2 张');
    assert.equal(posts[42].parent,posts[41].upload_id);
    assert.equal(posts[42].owner,'teacher-1');
    assert.equal((await records()).flat().filter(Boolean).length,0);
    await button('finish').click();
    await page.locator('#capture-dialog').waitFor({state:'hidden'});
    assert.deepEqual(await records(),[]);

    // A page from the previous version had the capture ID but no local photo copies.
    const old = [...receipts.values()][0];
    old.match_details.capture.id = 'a'.repeat(32);
    old.match_details.capture.closed = false;
    await page.evaluate(()=>sessionStorage.setItem('assignment-capture:1','a'.repeat(32)));
    await page.reload();
    await button('open').click();
    await status('已上传 1 张');
    assert.equal(posts.length,43);
    assert.equal(await page.evaluate(()=>sessionStorage.getItem('assignment-capture:1')),null);
    await setOffline(true);
    await button('shot').click();
    await status('已暂存 1 张');
    await setOffline(false);
    await status('已上传 2 张');
    assert.equal(posts.length,44);
    assert.equal((await records()).flat().filter(Boolean).length,0);

    await setOffline(true);
    await button('shot').click();
    await status('已暂存 1 张');
    await page.evaluate(()=>{
      const form=document.createElement('form');
      form.className='teacher-logout';
      form.addEventListener('submit',event=>event.preventDefault());
      document.body.append(form);
      form.requestSubmit();
    });
    await setOffline(false);
    await page.waitForFunction(()=>document.querySelector('#capture-result').textContent.includes('登录状态已变化'));
    assert.equal(posts.length,44);
    assert.equal((await records()).flat().filter(Boolean).length,1);
    assert.deepEqual(errors,[]);
    console.log('PASS: 38 receipts, 3 pending, only 2 new uploads; reconnection in page, quota failure, sign-in recovery, logout, account separation, second-page order and legacy receipts.');
  } finally {
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
