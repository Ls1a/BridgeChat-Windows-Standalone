/* With the isolated environment active, run node tests/ui_native.mjs.
 * Optional --installer PATH. Validate real local collaboration endpoints with isolated demo providers and no outbound traffic. */
import {createRequire} from 'node:module';
import {dirname,join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const studio = dirname(dirname(fileURLToPath(import.meta.url)));
const work = dirname(studio);
const {chromium} = createRequire(join(work,'tools','package.json'))('playwright-core');
const tmp=join(work,'tmp');
await fs.mkdir(tmp,{recursive:true});
const folder=await fs.mkdtemp(join(tmp,'ui-v2-'));
const env={HOME:folder,PATH:process.env.PATH,TEMP:folder,TMP:folder,TMPDIR:folder,LANG:'en_US.UTF-8',PYTHONNOUSERSITE:'1'};
Object.assign(process.env,{HOME:folder,TMPDIR:folder});
let ctx, page, svc, origin;
const errors=[],payload=[],operations=[];
const flags=process.argv.slice(2);
if(flags.length){
 assert.equal(flags.length,2);assert.equal(flags[0],'--installer');
 flags[1]=resolve(flags[1]);await fs.access(flags[1]);
}
const click=id=>page.locator('#'+id).click();
const btn=(s,sel='body')=>page.locator(sel).getByRole('button',{name:s,exact:true});
const seen=(selector,text)=>page.locator(selector).filter({hasText:text}).first().waitFor({state:'visible'});
const shot=async label=>{await page.mouse.move(2,2);await page.screenshot({path:join(tmp,'ui-'+label+'.png'),animations:'disabled'});};
const send=async s=>{await page.fill('#composerInput',s);await page.press('#composerInput','Enter');await seen('.msg-text',s);};
const size=async (width,height)=>{await page.setViewportSize({width,height});await page.waitForTimeout(400);};
const layout=async ()=>{
  const bad=await page.evaluate(()=>[...document.querySelectorAll('.chat-header,.composer-card,.composer-toolbar,.msg-body-col,.chat-main,.sidebar:not(.collapsed),.studio-modal-body')].filter(n=>n.clientWidth&&n.scrollWidth>n.clientWidth+2).map(n=>n.className));
  assert.deepEqual(bad,[]);
};
try{
 svc=spawn('python3',['-I','-B',join(studio,'tests','preview_v2.py'),...flags],{env,stdio:['ignore','pipe','inherit'],cwd:folder});
 const {value:url}=await createInterface({input:svc.stdout})[Symbol.asyncIterator]().next();
 origin=new URL(url).origin;
 assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
 ctx=await chromium.launchPersistentContext(join(folder,'profile'),{
   env,headless:true,executablePath:process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
   args:['--disable-background-networking','--disable-extensions','--disable-sync','--no-first-run',
     '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:0','--proxy-bypass-list=127.0.0.1'],
   serviceWorkers:'block',colorScheme:'light',locale:'zh-CN',viewport:{width:1512,height:1180}
 });
 const done=new Promise(resolve=>svc.on('exit',resolve));
 await ctx.route('**/*',async route=>{
   const req=route.request();
   if(new URL(req.url()).origin!==origin){errors.push('network outside fixture');return route.abort();}
   if(req.url().endsWith('/api/collab'))operations.push(req.postDataJSON());
   if(req.url().endsWith('/api/send'))payload.push(req.postDataJSON());
   return route.continue();
 });
 await ctx.addInitScript(()=>{
   let text='';
   Object.defineProperty(navigator,'clipboard',{value:{readText:async()=>text,writeText:async value=>{text=value}}});
 });
 page=await ctx.newPage();page.setDefaultTimeout(8500);
 page.on('pageerror',e=>errors.push(e.message));
 page.on('console',m=>{if(m.type()==='error'&&!m.text().includes('Failed to load resource')) errors.push(m.text());});
 page.on('response',r=>{if(r.status()>=400)errors.push('HTTP '+r.status()+' '+new URL(r.url()).pathname);});
 await page.goto(url);


 const panel=page.locator('#panelBody');
 const control=name=>panel.getByRole('switch',{name,exact:true});
 const checked=async name=>(await control(name).getAttribute('aria-checked'))==='true';
 const checkSwitch=async(name,expected)=>panel.locator('[role=switch][aria-label="'+name+'"][aria-checked="'+expected+'"]').waitFor();
 const set=async(name,value)=>{
   if(await checked(name)===value)return;
   await control(name).click();
   if(name==='双端互调'&&value){
     await seen('#panelBody','额度');
     await btn('确认开启','#panelBody').click();
   }
   await checkSwitch(name,value);
 };
 const item=name=>page.locator('.catalog-card').filter({has:page.getByText(name,{exact:true})});
 const cardBtn=(name,title)=>item(name).getByRole('button',{name:title,exact:true});
 const ready=async()=>{
   await page.locator('.bc-job').last().getByText('已完成',{exact:false}).waitFor();
   await page.locator('#liveStatusBar').waitFor({state:'hidden'});
 };
 const mode=flags.length?'installer':'source';
 await seen('#connLabel','模拟预览');
 await ready();
 await page.locator('#collabSide #nativeThreads').waitFor();
 await layout();await shot('native-home');
 await click('nativeThreads');await seen('#panelTitle','原生会话');
 assert.equal(await btn('打开 Codex','#panelBody').count(),0);
 assert.equal(await btn('打开 WorkBuddy Code 命令行','#panelBody').count(),0);
 assert.equal(await checked('保留客户端会话'),true);
 const autoBefore=await checked('自动打开 Codex');
 assert.equal(await checked('双端互调'),false);
 await layout();await shot('native');
 await btn('值班说明','#panelBody').click();
 for(const word of ['expert','team','used_connectors','bridgechat_standby','bridgechat_deliver','Codex 桌面对话'])await seen('#panelBody',word);
 await btn('返回','#panelBody').click();
 await set('自动打开 Codex',!autoBefore);await set('自动打开 Codex',true);
 await set('保留客户端会话',false);await checkSwitch('自动打开 Codex',false);
 await set('保留客户端会话',true);await set('自动打开 Codex',autoBefore);
 await set('仅原生会话',true);await set('双端互调',true);
 await click('panelClose');await click('catalogOpen');await seen('#catalogResults','示例日历');
 assert.equal(await page.locator('.catalog-card').count(),3);
 assert.equal(await btn('扫描缓存','#panelBody').count(),0);
 assert.equal(await btn('导入文件','#panelBody').count(),0);
 await layout();await shot('catalog');
 await set('按任务自动检索',false);
 await page.fill('#catalogQuery','会议纪要');assert.equal(await page.locator('.catalog-card').count(),1);
 await cardBtn('会议纪要','如何连接').click();await seen('#panelBody','专家团');await btn('返回','#panelBody').click();
 await page.fill('#catalogQuery','');
 await cardBtn('示例日历','允许只读查询').click();await seen('#panelBody','WorkBuddy');
 assert.equal(operations.filter(v=>v.op==='allow').length,0);
 await btn('确认允许只读','#panelBody').click();await cardBtn('示例日历','撤销只读').waitFor();
 const conn=await item('示例日历').getAttribute('data-entry-id'),expert=await item('公文审阅').getAttribute('data-entry-id');
 assert.deepEqual(operations.find(v=>v.op==='allow'),{op:'allow',id:conn,value:true});
 await cardBtn('示例日历','用于下一条').click();await cardBtn('公文审阅','用于下一条').click();
 await seen('#catalogFooter','未值班时仅参考简介');
 await btn('完成选择','#panelBody').click();await seen('#pickedScope','公文审阅');await seen('#pickedScope','示例日历');
 await send('请两位用示例日历复核通知的日期，未确认的日期请列为待核实项。');
 await ready();
 assert.equal(payload.at(-1).expert_id,expert);assert.deepEqual(payload.at(-1).connector_ids,[conn]);
 assert.equal(payload.at(-1).mode,'discuss');
 await page.locator('#pickedScope').waitFor({state:'hidden'});
 const stage=await page.locator('.msg-row.from-antigravity .msg-role-note').last().innerText();
 for(const s of ['公文审阅','未召唤','未确认使用','示例日历'])assert(stage.includes(s),stage);
 assert(!stage.includes('自报已用'));
 await shot('native-replies');
 await click('catalogOpen');await btn('最近协作','#panelBody').click();
 await seen('#panelBody','申请只读');await seen('#panelBody','未确认使用 示例日历');await seen('#panelBody','自报');
 await shot('native-receipt');
 await btn('返回目录','#panelBody').click();
 await cardBtn('示例日历','撤销只读').click();await btn('确认撤销','#panelBody').click();await cardBtn('示例日历','允许只读查询').waitFor();
 assert.deepEqual(operations.filter(o=>o.op==='allow').at(-1),{op:'allow',id:conn,value:false});
 await set('按任务自动检索',true);await click('panelClose');
 await click('targetWorkBuddy');
 await send('请用会议纪要模板整理任务分工。');await ready();
 assert(!Object.hasOwn(payload.at(-1),'expert_id'));assert(!Object.hasOwn(payload.at(-1),'connector_ids'));
 const latest=await page.locator('.msg-row.from-antigravity .msg-role-note').last().innerText();
 assert(latest.includes('会议纪要')&&latest.includes('未召唤'),latest);
 await click('nativeThreads');await checkSwitch('双端互调',true);await checkSwitch('仅原生会话',true);
 await btn('重新开始','#panelBody').first().click();await seen('#panelBody','历史记录会保留');
 await btn('重新开始','#panelBody').click();
 await seen('#panelBody','尚无回执');
 assert.deepEqual(operations.filter(v=>v.op==='reset').at(-1),{op:'reset',room_id:'local',actor:'codex'});
 await click('panelClose');
 await page.locator('.room-item').filter({hasText:'材料审阅'}).click();await seen('#activeRoomTitle','材料审阅');
 await click('nativeThreads');await checkSwitch('双端互调',true);await checkSwitch('仅原生会话',false);await set('双端互调',false);await click('panelClose');
 await page.reload();await seen('#activeRoomTitle','共享工作间');
 await size(1024,700);
 await page.locator('#collabInline #nativeThreads').waitFor();await click('nativeThreads');
 await checkSwitch('仅原生会话',true);await checkSwitch('双端互调',false);await checkSwitch('自动打开 Codex',autoBefore);
 await layout();await click('panelClose');
 await size(430,780);await click('nativeThreads');await layout();await shot('native-narrow');await click('panelClose');
 await click('catalogOpen');await layout();await shot('catalog-narrow');await click('panelClose');
 await click('btnQuit');await btn('退出工作台','#panelBody').click();await seen('#ended','已退出');
 assert.equal(await done,0);assert.deepEqual(errors,[]);
 console.log('PASS '+mode+' v2.2 real loopback collaboration endpoints, simulated providers, '+operations.length+' operations, '+payload.length+' tasks, unverified usage receipts, preferences/reload, desktop + narrow layout. initial auto_open='+autoBefore);
} catch(e){
 if(page)await shot('native-error');console.error(errors);throw e;
} finally{
 if(ctx)await ctx.close();if(svc&&svc.exitCode===null)svc.kill();
 await fs.rm(folder,{recursive:true,force:true});
}
