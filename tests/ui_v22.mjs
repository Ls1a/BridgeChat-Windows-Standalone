/* With the isolated environment active, run node tests/ui_v22.mjs.
 * Exercise the v2.2 collaboration controls with a synthetic, offline HTTP adapter. */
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
const shot=async label=>{await page.mouse.move(2,2);await page.screenshot({path:join(tmp,'v22-'+label+'.png'),animations:'disabled'});};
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

 const calls=[],entries=[
  {id:'e1',name:'材料审校专家',kind:'expert',description:'复核材料中的逻辑与表达',source:'手动登记',live:true,tags:['校对','文字'],connectors:['资料库']},
  {id:'t1',name:'项目团队',kind:'team',description:'会议议题与任务分工',source:'插件清单',live:false,tags:['会议'],connectors:[]},
  ...['资料库','本周日历','收件箱','项目文档'].map((name,i)=>({id:'c'+i,name,kind:'connector',description:'检索'+name+'的摘要',live:i%2===0,source:'模拟连接器',allowed:i>0,tags:[],connectors:[]}))
 ];
 const prefs={keep:true,auto_open:false,native_only:false,duplex:false,match:true};
 const threads={
   codex:{label:'保留会话',detail:'示例任务已交给 Codex。',can_open:true,can_reset:true},
   workbuddy:{label:'桌面值班',detail:'在本人开启值班的对话中查看。',can_open:false,can_reset:true}
 };
 let available=false,preview=true;
 await ctx.route('**/*',async route=>{
   const req=route.request(),path=new URL(req.url());
   if(path.origin!==origin){errors.push('network outside fixture');return route.abort();}
   if(path.pathname==='/api/state'){
     const res=await route.fetch(),state=await res.json();
     state.preview=preview;
     if(available)state.collaboration={...prefs,threads,cards:entries,recent:[{actor:'workbuddy',expert:'材料审校专家',connectors:['资料库'],detail:'示例任务 · 已交回'}]};
     else delete state.collaboration;
     return route.fulfill({response:res,json:state});
   }
   if(path.pathname==='/api/collab'){
     const c=req.postDataJSON();calls.push(c);
     if(c.op==='allow') entries.find(a=>a.id===c.id).allowed=c.value;
     if(c.op==='remove') entries.splice(entries.findIndex(a=>a.id===c.id),1);
     if(c.op==='add') entries.push({...c.entry,id:'new',source:'登记',live:false,allowed:false});
     if(c.op==='set')prefs[c.field]=c.value;
     if(c.op==='reset'||c.op==='open')assert(['workbuddy','codex'].includes(c.actor));
     return route.fulfill({status:200,json:{ok:true,detail:'已模拟 '+c.op}});
   }
   if(path.pathname==='/api/send'){
     const task=req.postDataJSON();payload.push(task);
     const {expert_id,connector_ids,...body}=task;
     return route.continue({postData:JSON.stringify(body)});
   }
   return route.continue();
 });
 await ctx.addInitScript(()=>{
   let text='';
   Object.defineProperty(navigator,'clipboard',{value:{readText:async()=>text,writeText:async value=>{text=value}}});
 });
 page=await ctx.newPage();page.setDefaultTimeout(6500);
 page.on('pageerror',e=>errors.push(e.message));
 const tick=async()=>{
   const req=page.waitForResponse(r=>r.url().endsWith('/api/state'));
   await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await req;await page.waitForTimeout(180);
 };
 const item=(id,text)=>btn(text,'#catalogResults [data-entry-id="'+id+'"]');
 const toggle=s=>page.locator('#panelBody').getByRole('switch',{name:s});
 const checkSwitch=async(s,on)=>page.locator('#panelBody [role=switch][aria-label="'+s+'"][aria-checked="'+on+'"]').waitFor();
 await page.goto(url);
 await seen('#connLabel','模拟预览');
 assert(!(await page.locator('#collabLinks').isVisible()));
 available=true;await tick();
 await shot('home');await layout();await click('nativeThreads');await seen('#panelTitle','原生会话');
 assert.equal(await btn('打开 Codex','#panelBody').count(),0);
 await click('panelClose');await click('catalogOpen');await seen('#catalogResults','材料审校专家');
 assert.equal(await btn('扫描缓存','#panelBody').count(),0);assert.equal(await btn('导入文件','#panelBody').count(),0);
 await shot('preview-catalog');await click('panelClose');
 preview=false;await tick();await click('nativeThreads');
 await btn('打开 Codex','#panelBody').click();await seen('#panelToast','模拟 open');
 assert.deepEqual(calls.at(-1),{op:'open',room_id:'local',actor:'codex'});
 await btn('重新开始','#panelBody').last().click();await seen('#panelBody','历史记录会保留');await btn('重新开始','#panelBody').click();
 await seen('#panelTitle','原生会话');
 assert.deepEqual(calls.at(-1),{op:'reset',room_id:'local',actor:'workbuddy'});
 await toggle('保留客户端会话').click();await checkSwitch('保留客户端会话',false);
 await toggle('自动打开 Codex').click();await checkSwitch('自动打开 Codex',true);
 await toggle('仅原生会话').click();await checkSwitch('仅原生会话',true);
 await toggle('双端互调').click();await seen('#panelBody','额度');assert.equal(prefs.duplex,false);
 await btn('取消','#panelBody').click();assert.equal(prefs.duplex,false);
 await toggle('双端互调').click();await btn('确认开启','#panelBody').click();await checkSwitch('双端互调',true);
 assert.deepEqual(calls.at(-1),{op:'set',room_id:'local',field:'duplex',value:true});await shot('native');
 await btn('专家与连接器','#panelBody').click();await seen('#catalogResults','资料库');
 await toggle('按任务自动检索').click();await checkSwitch('按任务自动检索',false);
 await page.fill('#catalogQuery','会议');assert.equal(await page.locator('.catalog-card').count(),1);
 await item('t1','如何连接').click();await seen('#panelBody','bridgechat_standby');await seen('#panelBody','bridgechat_deliver');
 await btn('返回','#panelBody').click();
 await page.fill('#catalogQuery','');await page.locator('[aria-label=筛选目录]').selectOption('connector');
 assert.equal(await page.locator('.catalog-card').count(),4);
 await item('c0','允许只读查询').click();await seen('#panelBody','只读');assert.equal(entries[2].allowed,false);
 await shot('approval');await btn('确认允许只读','#panelBody').click();await item('c0','撤销只读').waitFor();
 assert.deepEqual(calls.at(-1),{op:'allow',id:'c0',value:true});
 for(const n of [0,1,2,3])await item('c'+n,'用于下一条').click();
 await seen('#panelToast','最多选择 3 个');assert.equal(await page.locator('.catalog-card.selected').count(),3);
 await page.locator('[aria-label=筛选目录]').selectOption('expert');
 await item('e1','用于下一条').click();await btn('完成选择','#panelBody').click();
 await seen('#pickedScope','材料审校专家');
 await page.locator('.room-item').filter({hasText:'会议纪要'}).click();await seen('#activeRoomTitle','会议纪要');
 assert.equal(await page.locator('#pickedScope').isVisible(),false);
 await page.locator('.room-item').filter({hasText:'共享工作间'}).click();await seen('#pickedScope','资料库');
 await click('targetCodex');await send('单发无需专家');assert(!Object.hasOwn(payload.at(-1),'expert_id'));
 await seen('#pickedScope','已暂存');
 await click('targetDiscuss');await send('讨论并查阅资料库');
 assert.equal(payload.at(-1).expert_id,'e1');assert.deepEqual(payload.at(-1).connector_ids,['c0','c1','c2']);
 await page.locator('#pickedScope').waitFor({state:'hidden'});
 await click('catalogOpen');await item('t1','用于下一条').click();await btn('完成选择','#panelBody').click();
 await click('targetWorkBuddy');await send('团队复核');
 assert.equal(payload.at(-1).expert_id,'t1');assert.deepEqual(payload.at(-1).connector_ids,[]);
 await click('catalogOpen');await btn('最近协作','#panelBody').click();await seen('#panelBody','已交回');
 await btn('返回目录','#panelBody').click();
 await item('c0','撤销只读').click();await btn('确认撤销','#panelBody').click();await item('c0','允许只读查询').waitFor();
 assert(!entries[2].allowed);
 await btn('手动登记','#panelBody').click();await page.locator('[aria-label=登记类型]').selectOption('team');
 await page.fill('[aria-label=名称]','资料专班');await page.fill('[aria-label=标签]','会议, 中文，会议');
 await page.fill('[aria-label=关联连接器]','资料库');await btn('保存登记','#panelBody').click();await seen('#catalogResults','资料专班');
 assert.deepEqual(calls.at(-1).entry,{name:'资料专班',kind:'team',description:'',tags:['会议','中文'],connectors:['资料库']});
 await item('new','移除').click();await btn('确认移除','#panelBody').click();await seen('#panelTitle','专家与连接器');
 assert.equal(entries.length,6);
 await btn('扫描缓存','#panelBody').click();await seen('#panelBody','plugin.json');assert.notEqual(calls.at(-1).op,'scan');
 await btn('同意扫描','#panelBody').click();await seen('#panelTitle','专家与连接器');assert.deepEqual(calls.at(-1),{op:'scan'});
 const file=page.locator('#catalogFile');
 const manifest=Buffer.from('{"name":"mock","expertType":"agent"}');
 await file.setInputFiles({name:'plugin.json',mimeType:'application/json',buffer:manifest});
 await btn('确认导入','#panelBody').click();await seen('#panelTitle','专家与连接器');
 assert.deepEqual(calls.at(-1),{op:'import',data:manifest.toString('base64')});
 const n=calls.length;
 await file.setInputFiles({name:'example.zip',mimeType:'application/zip',buffer:Buffer.alloc(4*1024*1024+1)});
 await seen('#panelToast','4 MiB');assert.equal(calls.length,n);
 await click('panelClose');await size(970,700);await page.locator('#collabInline #nativeThreads').waitFor();await layout();
 await size(430,780);await click('catalogOpen');await layout();await shot('narrow');await click('panelClose');
 await click('btnQuit');await btn('退出工作台','#panelBody').click();await seen('#ended','已退出');assert.equal(await done,0);
 assert.deepEqual(errors,[]);console.log('PASS v2.2 synthetic collaboration controls, scoped sends, consent, metadata import, cross-room isolation, preview limits and responsive layout');
} catch(e) {
 if(page)await shot('error');console.error(errors);throw e;
} finally {
 if(ctx)await ctx.close();
 if(svc&&svc.exitCode===null)svc.kill();
 await fs.rm(folder,{recursive:true,force:true});
}
