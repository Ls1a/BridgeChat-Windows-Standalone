/* From the project root source work/env.sh, then run node work/studio/tests/ui_v2_update.mjs.
 * Simulate the update transport against isolated workspaces. No external network. */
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
const env={...(process.platform==='win32'?{SystemRoot:process.env.SystemRoot,USERPROFILE:folder,PYTHONUTF8:'1'}:{}),HOME:folder,PATH:process.env.PATH,TEMP:folder,TMP:folder,TMPDIR:folder,LANG:'en_US.UTF-8',PYTHONNOUSERSITE:'1'};
if(process.platform==='win32'){
  // Chrome must resolve the Windows known folders before it can recognise a separate test profile.
  Object.assign(env,{WINDIR:env.SystemRoot,LOCALAPPDATA:join(folder,'AppData','Local'),APPDATA:join(folder,'AppData','Roaming')});
  await Promise.all([env.LOCALAPPDATA,env.APPDATA].map(dir=>fs.mkdir(dir,{recursive:true})));
}
Object.assign(process.env,{HOME:folder,TMPDIR:folder});
let ctx, page, svc, origin;
const errors=[];
const click=id=>page.locator('#'+id).click();
const btn=(s,sel='body')=>page.locator(sel).getByRole('button',{name:s,exact:true});
const seen=(selector,text)=>page.locator(selector).filter({hasText:text}).first().waitFor({state:'visible'});
const shot=async label=>{await page.mouse.move(2,2);await page.screenshot({path:join(tmp,'studio-'+label+'.png'),animations:'disabled'});};
const layout=async ()=>{
  const bad=await page.evaluate(()=>[...document.querySelectorAll('.chat-header,.composer-card,.composer-toolbar,.msg-body-col,.chat-main,.sidebar:not(.collapsed),.studio-modal-body')].filter(n=>n.clientWidth&&n.scrollWidth>n.clientWidth+2).map(n=>n.className));
  assert.deepEqual(bad,[]);
};
try{
 svc=spawn(process.platform==='win32'?'python':'python3',['-I','-B',join(studio,'tests','preview_v2.py'),...process.argv.slice(2)],{env,stdio:['ignore','pipe','inherit'],cwd:folder});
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

 const u={version:'2.1.0',enabled:true,automatic:true,status:'idle',latest:'',kind:'',revision:'A',detail:'模拟更新服务'};
 const requests=[];
 let preview=true,running=false,loads=0,rejectFull=false,deferOnce=false;
 await ctx.route('**/*',async route=>{
   const req=route.request(),path=new URL(req.url());
   if(path.origin!==origin){errors.push('network outside fixture');return route.abort();}
   if(path.pathname==='/')loads++;
   if(path.pathname==='/api/state'){
     const res=await route.fetch(),state=await res.json();
     if(running)state.jobs.push({id:'test_running',message_id:'no_chat',status:'running',mode:'direct',target:'codex',actor:'codex',step:1,steps:1});
     return route.fulfill({response:res,json:{...state,preview,update:{...u}}});
   }
   if(path.pathname==='/api/update'){
     const {action}=req.postDataJSON();
     assert(!preview);requests.push(action);
     if(action==='check')u.status='current';
     if(action==='disable'||action==='enable')u.enabled=action==='enable';
     if(action==='auto_on'||action==='auto_off')u.automatic=action==='auto_on';
     if(['apply','auto_apply'].includes(action)){
       if(u.kind==='ui'){u.status='updated';u.revision+='1';}
       else if(deferOnce){deferOnce=false;u.status='waiting';u.detail='后台任务未完成';return route.fulfill({status:409,json:{ok:false,error:u.detail}});}
       else if(rejectFull)return route.fulfill({status:409,json:{ok:false,error:'模拟签名校验失败'}});
       else u.status='applying';
     }
     return route.fulfill({status:200,json:{ok:true,...u}});
   }
   return route.continue();
 });
 await ctx.addInitScript(()=>{
   let text='';
   Object.defineProperty(navigator,'clipboard',{value:{readText:async()=>text,writeText:async value=>{text=value}}});
   const now=Date.now;Date.now=()=>now()+(window.simulatedIdle||0);
 });
 page=await ctx.newPage();page.setDefaultTimeout(6500);
 page.on('pageerror',e=>errors.push(e.message));
 const poll=()=>page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
 const tick=async()=>{const response=page.waitForResponse(r=>r.url().endsWith('/api/state'));await poll();await response;await page.waitForTimeout(170);};
 const advance=()=>page.evaluate(()=>window.simulatedIdle=(window.simulatedIdle||0)+90000);
 const toggle=async(label,expected)=>{
   const n=page.getByRole('switch',{name:label,exact:true});
   await n.click();await page.locator('#versionControls [aria-label="'+label+'"][aria-checked="'+expected+'"]:enabled').waitFor();
 };
 await page.goto(url);
 await seen('#connLabel','模拟预览');await click('btnSettings');
 assert.equal(await page.locator('#versionControls button,#versionControls a').count(),0);
 await click('panelClose');
 preview=false;await tick();await click('btnSettings');
 await seen('#versionControls','2.1.0');await layout();
 assert.equal(await page.locator('#versionControls a').getAttribute('href'),'https://github.com/Ls1a/BridgeChat-Windows-Standalone/releases/latest');
 await btn('检查更新').click();await seen('#versionControls','已是最新版');
 await toggle('自动检查',false);await toggle('自动检查',true);await toggle('自动安装',false);await toggle('自动安装',true);
 assert.deepEqual(requests,['check','disable','enable','auto_off','auto_on']);
 await page.locator('#panelBody').evaluate(el=>el.scrollTop=0);await shot('updates');
 await click('panelClose');
 // Draft in another channel and unsaved note both survive a pending hot reload.
 await page.fill('#composerInput','尚未发送的草稿');
 await page.locator('.room-item').filter({hasText:'会议纪要'}).click();
 await seen('#activeRoomTitle','会议纪要');
 await page.locator('[data-tab=decisions]').click();await page.locator('#ownerNoteList button').click();
 await page.fill('#panelBody textarea','便签草稿');
 const base=loads;
 Object.assign(u,{kind:'ui',status:'updated',revision:'B',latest:'2.1.1'});
 await advance();await tick();assert.equal(loads,base);
 assert.equal(await page.inputValue('#panelBody textarea'),'便签草稿');
 await btn('保存便签','#panelBody').click();await seen('#ownerNoteList','便签草稿');
 await advance();await tick();
 await seen('#updateMessage','草稿');await click('updateAction');assert.equal(loads,base);
 await page.locator('.room-item').filter({hasText:'共享工作间'}).click();await seen('#activeRoomTitle','共享工作间');
 assert.equal(await page.inputValue('#composerInput'),'尚未发送的草稿');
 await page.fill('#composerInput','');
 await page.locator('.room-item').filter({hasText:'会议纪要'}).click();
 await seen('#activeRoomTitle','会议纪要');
 running=true;await advance();await tick();assert.equal(loads,base);
 running=false;
 await Promise.all([page.waitForEvent('load'),poll()]);await seen('#activeRoomTitle','会议纪要');
 assert.equal(loads,base+1);
 // One click applies and reloads when safe.
 Object.assign(u,{automatic:false,kind:'ui',status:'ready',latest:'2.1.2'});
 await tick();await seen('#updateAction','立即刷新');
 await Promise.all([page.waitForEvent('load'),click('updateAction')]);await seen('#connLabel','本机在线');
 assert.equal(requests.at(-1),'apply');
 // Do not restart during tasks, with unsent text, while a modal is open, or with a busy peer tab.
 Object.assign(u,{kind:'full',status:'ready',latest:'2.1.3',automatic:true});
 await page.fill('#composerInput','待发送');
 await advance();await tick();
 await click('updateAction');
 await seen('#toast','草稿');await page.fill('#composerInput','');
 await click('btnSettings');await advance();await tick();await click('panelClose');
 running=true;await advance();await tick();running=false;
 const peer=await ctx.newPage();await peer.goto(url);await peer.locator('#composerInput').fill('另一个窗口的草稿');
 await peer.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await page.waitForTimeout(260);
 await page.bringToFront();await tick();await click('btnSettings');await btn('更新并重启','#versionControls').click();await seen('#panelToast','其他窗口');
 await click('panelClose');assert.equal(requests.filter(r=>r==='auto_apply').length,0);
 await peer.close();rejectFull=true;deferOnce=true;
 await advance();await tick();await seen('#updateMessage','后台任务未完成');
 u.status='ready';
 await advance();await tick();await seen('#toast','模拟签名校验失败');
 await advance();await tick();assert.equal(requests.filter(r=>r==='auto_apply').length,2);
 rejectFull=false;u.automatic=false;await tick();await seen('#updateAction','更新并重启');
 assert.equal(requests.at(-1),'auto_apply');
 await click('updateAction');await seen('#updateMessage','重启');await shot('restart');
 assert.equal(requests.at(-1),'apply');assert(await page.locator('#app').evaluate(el=>el.inert));
 u.status='error';await tick();await seen('#updateMessage','更新未完成');
 await click('btnQuit');await btn('退出工作台','#panelBody').click();await seen('#ended','已退出');
 assert.equal(await done,0);assert.deepEqual(errors,[]);
 console.log('PASS v2.4 isolated update controls, draft protection, revision reload, busy tabs, single click, failure throttling and idle apply');
} catch(e){
 console.error(e,errors);if(page)await shot('update-error');throw e;
}finally{
 if(ctx){await ctx.unrouteAll({behavior:'wait'});await ctx.close();}if(svc?.pid&&svc.exitCode===null&&svc.signalCode===null){
   const closed=new Promise(resolve=>svc.once('close',resolve));
   if(svc.kill())await closed;
 }
 await fs.rm(folder,{recursive:true,force:true,maxRetries:5,retryDelay:100});
}

