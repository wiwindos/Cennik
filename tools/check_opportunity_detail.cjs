"use strict";
const {chromium}=require(process.argv[2]),assert=require('node:assert/strict'),path=require('node:path');
// Validate native link selection without changing the live page's state.
const vm=require('node:vm'),fs=require('node:fs'),sandbox={window:{CennikNames:{label:(k,id,n)=>n,profession:n=>n}},document:{addEventListener:()=>{}},IntersectionObserver:class{}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../src/ahledger/static/next-detail.js'),'utf8'),sandbox);
const sample={id:'x',strategy_id:'simple_craft',item_id:2589,item_name:'Linen',quantity:1,buy_price_copper:10,roi_percent:1,details:{recipe:{spell_id:3756}},risk_flags:[],costs_included:[],costs_excluded:[]};
for(const [family,expected] of [['forever','forever/'],['classic','classic/'],['retail','']]){
 const html=sandbox.window.CennikDetail.render(sample,null,{money:String,date:String,labels:{},npcHtml:()=>'',marketInfo:()=>({client_family:family})});
 assert.ok(html.includes(`https://www.wowhead.com/${expected}item=2589`));
 assert.ok(html.includes(`https://www.wowhead.com/${expected}spell=3756`));
}
(async()=>{const browser=await chromium.launch({executablePath:process.argv[3],headless:true}),context=await browser.newContext({viewport:{width:1500,height:950},permissions:['clipboard-read','clipboard-write']}),page=await context.newPage(),errors=[];
page.on('pageerror',e=>errors.push(String(e)));
await page.route('https://nether.wowhead.com/**',r=>r.fulfill({json:{icon:'inv_fabric_linen_01'},headers:{'access-control-allow-origin':'*'}}));
await page.route('https://wow.zamimg.com/**',r=>r.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2ioAAAAASUVORK5CYII=','base64')}));
try{
 await page.goto(process.argv[5]);await page.locator('[data-opportunity]').first().click();
 const card=page.locator('.opportunity-detail');await card.waitFor();
 assert.equal(await card.locator('[data-detail-section=materials]').getAttribute('open'),'');
 assert.match(await card.innerText(),/Навык: 175/);
 assert.equal(await card.locator('a[href="https://www.wowhead.com/forever/item=2589"]').first().count(),1);
 assert.ok(await card.locator('a[href="https://www.wowhead.com/forever/spell=100"]').count());
 assert.ok(await card.locator('.disenchant-outcome').evaluate(e=>Boolean(e.compareDocumentPosition(document.querySelector('[data-detail-section=materials]'))&Node.DOCUMENT_POSITION_FOLLOWING)));
 await page.waitForFunction(()=>document.querySelector('.opportunity-detail')?.innerText.includes('Медиана 30 д.: 1 с'));
 assert.match(await card.innerText(),/\+10\.0%/);
 assert.match(await card.innerText(),/Снимок: 1 с 40 м/);
 await card.locator('[data-copy-name]').first().click();
 assert.match(await page.evaluate(()=>navigator.clipboard.readText()),/Craft fixture 0/);
 await card.locator('#batches').fill('3');
 await page.evaluate(()=>{document.querySelector('.opportunity-detail').scrollIntoView({block:'start'});});
 await page.mouse.wheel(0,700);await page.waitForTimeout(100);
 const top=await card.evaluate(e=>e.getBoundingClientRect().top);assert.ok(top>=14&&top<25,'Detail follows document scroll: '+top);
 await card.evaluate(e=>e.scrollTop=420);const scroll=await card.evaluate(e=>e.scrollTop);
 await page.request.post(process.argv[5]+'/fixture/rehome');
 await page.waitForFunction(()=>document.querySelector('.opportunity-detail')?.dataset.detailId==='second-0',null,{timeout:20000});
 assert.equal(await card.locator('#batches').inputValue(),'3');
 assert.ok(Math.abs(await card.evaluate(e=>e.scrollTop)-scroll)<30,'Internal scroll retained');
 // Selection survives a page that does not contain the selected row.
 await page.locator('[data-action=next]').click();assert.equal(await card.count(),1);
 await page.locator('[data-action=previous]').click();
 await card.evaluate(e=>{e.scrollTop=0;e.scrollIntoView({block:'start'});});
 await page.waitForFunction(()=>document.querySelector('.opportunity-detail [data-icon-item] img'));
 await page.waitForTimeout(200);await page.screenshot({path:path.join(process.argv[4],'detail-desktop.png'),fullPage:false});
 await page.setViewportSize({width:390,height:844});await card.evaluate(e=>e.scrollIntoView({block:'start'}));
 assert.equal(await card.evaluate(e=>getComputedStyle(e).position),'static');
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 await page.screenshot({path:path.join(process.argv[4],'detail-mobile.png'),fullPage:false});
 await page.request.post(process.argv[5]+'/fixture/remove-selected');
 await page.waitForFunction(()=>document.querySelector('.opportunity-detail [data-action=publish]')?.disabled===true,null,{timeout:15000});
 assert.match(await card.innerText(),/Карточка сохранена для просмотра/);
 assert.deepEqual(errors,[]);console.log(JSON.stringify({sticky:true,open_materials:true,skill:true,wowhead_ids:true,clipboard:true,medians:true,refresh_keeps_selection:true,pagination_keeps_selection:true,mobile:true,errors}));
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1);});
