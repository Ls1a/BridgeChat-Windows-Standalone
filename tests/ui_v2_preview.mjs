/* From the project root source work/env.sh, then run node work/studio/tests/ui_v2_preview.mjs.
 * Check the genuine preview fixture in an isolated browser. */
import {createRequire} from 'node:module';
import {dirname,join} from 'node:path';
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
const errors=[],payload=[];
const click=id=>page.locator('#'+id).click();
const btn=(s,sel='body')=>page.locator(sel).getByRole('button',{name:s,exact:true});
const seen=(selector,text)=>page.locator(selector).filter({hasText:text}).first().waitFor({state:'visible'});
const shot=async label=>{await page.mouse.move(2,2);await page.screenshot({path:join(tmp,'studio-'+label+'.png'),animations:'disabled'});};
const send=async s=>{await page.fill('#composerInput',s);await page.press('#composerInput','Enter');await seen('.msg-text',s);};
const size=async (width,height)=>{await page.setViewportSize({width,height});await page.waitForTimeout(400);};
const layout=async ()=>{
  const bad=await page.evaluate(()=>[...document.querySelectorAll('.chat-header,.composer-card,.composer-toolbar,.msg-body-col,.chat-main,.sidebar:not(.collapsed),.studio-modal-body')].filter(n=>n.clientWidth&&n.scrollWidth>n.clientWidth+2).map(n=>n.className));
  assert.deepEqual(bad,[]);
};
try{
 svc=spawn('python3',['-I','-B',join(studio,'tests','preview_v2.py'),...process.argv.slice(2)],{env,stdio:['ignore','pipe','inherit'],cwd:folder});
 const {value:url}=await createInterface({input:svc.stdout})[Symbol.asyncIterator]().next();
 origin=new URL(url).origin;
 assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
 ctx=await chromium.launchPersistentContext(join(folder,'profile'),{
   env,headless:true,executablePath:process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
   args:['--disable-background-networking','--disable-extensions','--disable-sync','--no-first-run',
     '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:0','--proxy-bypass-list=127.0.0.1'],
   serviceWorkers:'block',colorScheme:'light',locale:'zh-CN',viewport:{width:1512,height:1060}
 });
 const done=new Promise(resolve=>svc.on('exit',resolve));
 await ctx.route('**/*',async route=>{
   const req=route.request();
   if(new URL(req.url()).origin!==origin){errors.push('network outside fixture');return route.abort();}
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
 await page.goto(url);

 await seen('#connLabel','模拟预览');
 await seen('.bc-job','已完成');
 assert.equal(await page.locator('.ext-assist-row').count(),8);
 assert.equal(await page.locator('.msg-row').count(),4);
 assert.equal(await page.locator('.room-item').count(),3);
 assert.equal(await page.locator('.msg-row.is-decision').count(),1);
 assert(!page.url().includes('#'));
 await page.waitForTimeout(350);
 await shot('discussion');await layout();
 await click('btnThemeToggle');await page.waitForTimeout(450);await shot('dark');
 await click('btnThemeToggle');await page.waitForTimeout(450);
 await click('btnSettings');await shot('settings');
 await page.locator('#panelBody .ext-assist-row').nth(1).click();
 assert.equal(await page.locator('[type=password]').count(),0);
 await shot('workbuddy');
 await click('panelClose');
 await page.locator('[data-tab=decisions]').click();await shot('decisions');await page.locator('[data-tab=overview]').click();
 await click('expertCenterOpen');await shot('experts');await click('panelClose');
 await page.locator('.room-item').filter({hasText:'会议纪要'}).click();
 await seen('#activeRoomTitle','会议纪要');await shot('empty');
 await page.locator('[aria-label="主讲助手"]').selectOption('workbuddy');
 await send('请拟一个项目会议纪要模板');await seen('#liveStatusBar','WorkBuddy');
 await shot('running');
 await seen('.bc-job','已完成');
 assert.equal(payload.at(-1).lead,'workbuddy');
 assert.equal(await page.locator('.msg-row').count(),4);
 assert.equal(await page.locator('.msg-row.is-decision .msg-name').innerText(),'WorkBuddy');
 await click('targetCodex');await send('请进一步简化。');
 await seen('.bc-job','处理中');await click('btnStopTask');await seen('.bc-job','已停止');
 await btn('重试').click();await page.locator('.bc-job').last().getByText(/已完成/).waitFor();
 await page.reload();await seen('.bc-job','已完成');
 await size(1280,800);await shot('compact');await layout();
 await size(1032,700);await shot('small');await layout();
 await size(430,780);await shot('narrow');await layout();
 await click('btnQuit');await btn('退出工作台','#panelBody').click();await seen('#ended','已退出');
 assert.equal(await done,0);
 assert.deepEqual(errors,[]);
 console.log('PASS official v2 preview + local fixture, automatic rounds, stop/retry, reload, mixed layouts and clean shutdown.');
} catch (e){
 if(page)await shot('error');
 console.error(errors);
 throw e;
} finally {
 if(ctx)await ctx.close();if(svc&&svc.exitCode===null) svc.kill();
 await fs.rm(folder,{recursive:true,force:true});
}

