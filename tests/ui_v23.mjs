/* With the isolated environment active, run node tests/ui_v23.mjs.
 * Default isolated mock, --live for the preview's genuine local API, --installer PATH for the extracted bundle. */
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
const env={...(process.platform==='win32'?{SystemRoot:process.env.SystemRoot,USERPROFILE:folder,PYTHONUTF8:'1'}:{}),HOME:folder,PATH:process.env.PATH,TEMP:folder,TMP:folder,TMPDIR:folder,LANG:'en_US.UTF-8',PYTHONNOUSERSITE:'1'};
if(process.platform==='win32'){
  // Chrome must resolve the Windows known folders before it can recognise a separate test profile.
  Object.assign(env,{WINDIR:env.SystemRoot,LOCALAPPDATA:join(folder,'AppData','Local'),APPDATA:join(folder,'AppData','Roaming')});
  await Promise.all([env.LOCALAPPDATA,env.APPDATA].map(dir=>fs.mkdir(dir,{recursive:true})));
}
Object.assign(process.env,{HOME:folder,TMPDIR:folder});
let ctx, page, svc, origin;
const errors=[],payload=[],operations=[];
const flags=process.argv.slice(2);
const live=flags.includes('--live')||flags.includes('--installer');
if(flags[0]==='--live')flags.shift();
if(flags.length){
 assert.equal(flags.length,2);assert.equal(flags[0],'--installer');
 flags[1]=resolve(flags[1]);await fs.access(flags[1]);
}
const click=id=>page.locator('#'+id).click();
const btn=(s,sel='body')=>page.locator(sel).getByRole('button',{name:s,exact:true});
const seen=(selector,text)=>page.locator(selector).filter({hasText:text}).first().waitFor({state:'visible'});
const shot=async label=>{await page.mouse.move(2,2);await page.screenshot({path:join(tmp,(live?'v23-':'v23-mock-')+label+'.png'),animations:'disabled'});};
const send=async s=>{await page.fill('#composerInput',s);await page.press('#composerInput','Enter');await seen('.msg-text',s);};
const size=async (width,height)=>{await page.setViewportSize({width,height});await page.waitForTimeout(400);};
const layout=async ()=>{
  const bad=await page.evaluate(()=>[...document.querySelectorAll('.chat-header,.composer-card,.composer-toolbar,.msg-body-col,.chat-main,.sidebar:not(.collapsed),.studio-modal-body')].filter(n=>n.clientWidth&&n.scrollWidth>n.clientWidth+2).map(n=>n.className));
  assert.deepEqual(bad,[]);
};
try{
 svc=spawn(process.platform==='win32'?'python':'python3',['-I','-B','-X','utf8',join(studio,'tests','preview_v2.py'),...flags],{env,stdio:['ignore','pipe','inherit'],cwd:folder});
 const {value:url}=await createInterface({input:svc.stdout})[Symbol.asyncIterator]().next();
 origin=new URL(url).origin;
 assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
 ctx=await chromium.launchPersistentContext(join(folder,'profile'),{
   env,headless:true,executablePath:process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
   args:['--disable-background-networking','--disable-extensions','--disable-sync','--no-first-run',
     '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:0','--proxy-bypass-list=127.0.0.1'],
   serviceWorkers:'block',colorScheme:'light',locale:'zh-CN',viewport:{width:1440,height:1152}
 });
 const done=new Promise(resolve=>svc.on('exit',resolve));

 const mock={mirror:false,intent:false,duplex:false,match:true,keep:true,native_only:false,auto_open:false,desktop_pair:false,transcripts:[]};
 const codex={configured:true,waiting:false};
 const clientFlags={codex:{},workbuddy:{}},syncOps=[];
 let recovery=null;
 const pairOps=[],pair={codex:[],codex_pending:false,wb:[],wb_current:'演示甲',wb_efforts:{'演示甲':['中','高']},selection:{},shift:{state:'none'}};
 const assistant={state:'inactive',detail:'离线演示，不会连接真实助理。',checked:0};
 const issuer='https://auth.example.invalid';
 const login_service={issuer:'',status:'disabled',detail:'尚未配置管理员登录服务。'};
 const mockText='读书会通知\n\n我 · 提问\n请接力写一则周三活动预告。\n\nCodex · 起草\n先发布预告，请大家预留时间。\n\nWorkBuddy · 复核交付\n周三下午举办读书会，欢迎参加。具体时间与地点另行通知。';
 let preview=true;
 await ctx.route('**/*',async route=>{
   const req=route.request(),path=new URL(req.url());
   if(path.origin!==origin){errors.push('network outside fixture');return route.abort();}
   if(!live&&['/api/install','/api/login'].includes(path.pathname)){
     errors.push('unexpected CLI operation: '+path.pathname);
     return route.fulfill({status:400,json:{ok:false}});
   }
   if(path.pathname==='/api/send'){
     const message=req.postDataJSON();payload.push(message);
     if(!live&&message.rounds>3)return route.fulfill({status:200,json:{ok:true}});
   }
   if(path.pathname==='/api/sync'&&!live){
     const op=req.postDataJSON();syncOps.push(op);
     if(preview||op.action!=='auto'||!Object.hasOwn(clientFlags,op.client))errors.push('unexpected connection change');
     else clientFlags[op.client].registered=true;
     return route.fulfill({status:200,json:{ok:true}});
   }
   if(path.pathname==='/api/pair'&&!live){
     const {action,...args}=req.postDataJSON();pairOps.push({action,...args});
     if(preview||action==='codex')errors.push('unexpected pair operation: '+action);
     if(action==='workbuddy')pair.wb=['演示甲','演示乙'];
     if(action==='efforts')pair.wb_efforts[args.wb_model]=['普通','深度'];
     if(action==='save'){
       const {room_id,...selection}=args;
       pair.selection=selection;
     }
     if(action==='chat')pair.codex_pending=true;
     if(action==='both'){
        if(Object.values(clientFlags).some(c=>c.registered===false||c.paused||c.launch===''))errors.push('standby before desktop setup');
       if(!codex.waiting)pair.codex_pending=true;
       if(pair.shift.state!=='ready')pair.shift={state:'pending',model:pair.selection.wb_model,effort:pair.selection.wb_effort};
     }
     return route.fulfill({status:200,json:{ok:true}});
   }
   if(path.pathname==='/api/state'&&!live){
     const res=await route.fetch(),data=await res.json();
     data.preview=preview;
     const j=data.jobs.at(-1);
      if(!preview&&j&&recovery)Object.assign(j,recovery);
     if(mock.mirror&&j?.mode==='relay'&&j.status==='done'&&!mock.transcripts.length){
       mock.transcripts.push({job_id:j.id,complete:true,detail:'模拟全文回执 · 接收情况以本机记录为准。'},
        {job_id:'over_limit',complete:false,detail:'超过 40,000 字，全文保留在本机。'});
     }
     Object.assign(data.collaboration,mock);Object.assign(data.agents.workbuddy,{assistant,login_service});
     if(!preview){
       data.pair_options=pair;
       data.agents.workbuddy.waiting=pair.shift.state==='ready';
       for(const actor of ['codex','workbuddy']){
         Object.assign(data.clients[actor],{registered:true,connected:true,detected:true,launch:'mock-'+actor},clientFlags[actor]);
       }
       const configured=login_service.status==='success';
       Object.assign(data.agents.workbuddy,{configured,route:configured?'openapi':'auto'});
       Object.assign(data.agents.codex,codex);
     }
     return route.fulfill({response:res,json:data});
   }
   if(path.pathname==='/api/collab'){
     const a=req.postDataJSON();operations.push(a);
     if(!live){
       let result={ok:true};
       if(a.op==='set'){
         mock[a.field]=a.value;
          if(a.field==='mirror'&&a.value)Object.assign(mock,{keep:true,desktop_pair:false});
          if(a.field==='desktop_pair'&&a.value)Object.assign(mock,{mirror:false,auto_open:false});
       }
       if(a.op==='probe'){assistant.checked=Date.now()/1000;result.detail=assistant.detail;}
       if(a.op==='authorize'){
         assert(!preview);assert.deepEqual(a,{op:'authorize',issuer});
         Object.assign(login_service,{status:'pending',detail:'核对码 mock1234。请在浏览器核对域名和核对码，一致才继续。'});
       }
       if(a.op==='cancel_login'){
         assert(!preview);assert.deepEqual(a,{op:'cancel_login'});
         Object.assign(login_service,{status:'ready',detail:'本次授权已取消。'});
       }
       if(a.op==='transcript'){
         const log=mock.transcripts.find(t=>t.job_id===a.id);assert(log);
         result.text=a.id==='over_limit'?'文'.repeat(40001):mockText;result.detail=log.detail;
       }
       return route.fulfill({status:200,json:result});
     }
   }
   return route.continue();
 });
 await ctx.addInitScript(()=>{
   let text='';
   Object.defineProperty(navigator,'clipboard',{value:{readText:async()=>text,writeText:async value=>{text=value}}});
 });
 page=await ctx.newPage();page.setDefaultTimeout(12000);
 page.on('pageerror',err=>errors.push(err.stack||err.message));
 page.on('response',r=>{if(r.status()>=400)errors.push('HTTP '+r.status()+' '+new URL(r.url()).pathname);});
 const panel=page.locator('#panelBody');
 const control=name=>panel.getByRole('switch',{name,exact:true});
 const checkSwitch=async(name,expected)=>panel.locator('[role=switch][aria-label="'+name+'"][aria-checked="'+expected+'"]').waitFor();
 const tick=async()=>{
   const req=page.waitForResponse(r=>r.url().endsWith('/api/state'));
   await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await req;await page.waitForTimeout(180);
 };
 const blocked=async draft=>{
   const before=payload.length;
   await page.fill('#composerInput',draft);await page.press('#composerInput','Enter');
   await page.locator('#panelClose').waitFor();await click('panelClose');
   assert.equal(await page.inputValue('#composerInput'),draft);
   assert.equal(payload.length,before);
 };
 await page.goto(url);await seen('#connLabel','模拟预览');await seen('#mirrorQuick','双人设置');
 await layout();await shot('home');
 await click('nativeThreads');await seen('#assistantAccess','本地助理');await checkSwitch('双端留全文',false);
 await seen('#assistantAccess','自动续期需要管理员配置');assert.equal(await btn('授权本地助理').count(),0);
 await btn('检查本地助理','#assistantAccess').click();await seen('#panelToast','离线演示');
 assert.deepEqual(operations.at(-1),{op:'probe'});
 await btn('WorkBuddy 接单设置','#assistantAccess').click();await seen('#panelTitle','WorkBuddy');
 await seen('#panelBody','本地助理');await seen('#panelBody','过期后需自行更新');assert.equal(await btn('授权本地助理').count(),0);
 await click('panelClose');
 await click('catalogOpen');await checkSwitch('按用途匹配连接器',false);
 await control('按用途匹配连接器').click();await seen('#panelBody','标签');await seen('#panelBody','查询');await seen('#panelBody','双方');
 await btn('取消','#panelBody').click();await checkSwitch('按用途匹配连接器',false);
 assert(!operations.some(a=>a.field==='intent'));
 await control('按用途匹配连接器').click();await btn('确认按用途匹配','#panelBody').click();await checkSwitch('按用途匹配连接器',true);
 assert.deepEqual(operations.at(-1),{op:'set',room_id:'local',field:'intent',value:true});
 assert(!operations.some(a=>a.op==='allow'));await shot('catalog');
 await control('按用途匹配连接器').click();await checkSwitch('按用途匹配连接器',false);
 await click('panelClose');
  await click('mirrorQuick');await seen('#panelBody','一键配置双人讨论');await layout();await shot('quick');
  await btn('一键配置双人讨论','#panelBody').click();await seen('#panelBody','已配置双人讨论');
  assert.deepEqual(operations.at(-1),{op:'set',room_id:'local',field:'desktop_pair',value:true});
  await btn('去双人讨论','#panelBody').click();await seen('#agentExecControls','双端值班中');
  const rounds=page.getByLabel('讨论轮次',{exact:true});
  await rounds.selectOption('5');await seen('#agentExecControls','11 次');
  await rounds.selectOption('custom');
  const number=panel.getByLabel('讨论轮数',{exact:true}),applyRounds=btn('应用轮数','#panelBody');
  for(const n of ['0','21','1.5','']){await number.fill(n);assert(await applyRounds.isDisabled());}
  await number.fill('20');await seen('#panelBody','41 次');await shot('custom-rounds');await applyRounds.click();
  await seen('#agentExecControls','41 次');
  await page.fill('#composerInput','长讨论确认测试');
  const count=payload.length;
  await page.press('#composerInput','Enter');await seen('#panelBody','41 次');
  assert.equal(payload.length,count);await btn('取消','#panelBody').click();
  assert.equal(await page.inputValue('#composerInput'),'长讨论确认测试');
  if(!live){
    await rounds.selectOption('custom');await number.fill('7');await applyRounds.click();
    await seen('#agentExecControls','15 次');await click('btnSendMsg');
    await seen('#panelTitle','7 轮');await btn('确认发送','#panelBody').click();
    await page.waitForFunction(()=>document.querySelector('#composerInput').value==='');
    assert.equal(payload.length,count+1);assert.equal(payload.at(-1).rounds,7);
    await rounds.selectOption('1');
    preview=false;await tick();
    await seen('#agentExecControls','开启双方值班');
    await click('mirrorQuick');
    await seen('#panelBody .duty-state','ChatGPT · 未值班');await seen('#panelBody .duty-state','WorkBuddy · 未值班');
    await btn('模型与思考','#panelBody').click();
    const choose=(label,value)=>panel.getByLabel(label,{exact:true}).selectOption(value);
    await seen('#panelBody','跟随 ChatGPT 值班对话');
    assert.equal(await btn('刷新 Codex 模型','#panelBody').count(),0);
    assert(await panel.getByLabel('WorkBuddy 思考强度').isDisabled());
    await btn('刷新 WorkBuddy 模型','#panelBody').click();
    await choose('WorkBuddy 模型','演示乙');await choose('WorkBuddy 思考强度','深度');
    await tick();await layout();await shot('pair-models');
    await size(430,780);await layout();await shot('pair-models-narrow');await size(1440,1152);
    await btn('保存设置','#panelBody').click();await seen('#panelBody','开启双方值班');
    assert.deepEqual(pairOps,[{action:'workbuddy'},{action:'efforts',wb_model:'演示乙'},
      {action:'save',room_id:'local',model:'',effort:'',wb_model:'演示乙',wb_effort:'深度'}]);
    await layout();await shot('desktop-start');
    await click('panelClose');await click('pairModelsQuick');
    assert.equal(await panel.getByLabel('WorkBuddy 模型').inputValue(),'演示乙');
    await click('panelClose');await btn('开启双方值班','#agentExecControls').click();
    const starts=()=>pairOps.filter(x=>x.action==='both');
    const start={action:'both',room_id:'local'};
    await btn('等待接单 · 刷新','#agentExecControls').click();
    await tick();await click('mirrorQuick');
    await seen('#panelBody .duty-state','ChatGPT · 等待接单');await seen('#panelBody .duty-state','WorkBuddy · 等待接单');
    assert.equal(await btn('开启双方值班','#panelBody').count(),0);
    assert.deepEqual(starts(),[start]);
    await click('panelClose');
    // A CLI install and an MCP connection are not a desktop duty acknowledgement.
    const draft='请为周五午间的图书交换写预告。';
    codex.waiting=true;pair.codex_pending=false;await tick();await blocked(draft);
    codex.waiting=false;pair.shift.state='ready';await tick();
    await seen('#agentExecControls','开启 ChatGPT 值班');await blocked(draft);
    await btn('开启 ChatGPT 值班','#agentExecControls').click();
    await seen('#agentExecControls','等待接单');assert.deepEqual(starts(),[start,start]);
    assert.equal(pair.shift.state,'ready');
    Object.assign(codex,{configured:false,waiting:true});pair.codex_pending=false;
    await tick();await seen('#agentExecControls','双端值班中');await seen('#mirrorQuick','正在值班');
    await click('mirrorQuick');
    await seen('#panelBody .duty-state','ChatGPT · 正在值班');await seen('#panelBody .duty-state','WorkBuddy · 正在值班');
    await layout();await shot('desktop-ready');await click('panelClose');
    const sent=payload.length;
    await click('btnSendMsg');await seen('.msg-text',draft);
    assert.equal(payload.length,sent+1);assert.equal(payload.at(-1).mode,'discuss');
    assert.equal(payload.at(-1).rounds,1);
    await page.locator('.bc-job').last().getByText('已完成',{exact:false}).waitFor();
    assert(!pairOps.some(op=>['start','codex'].includes(op.action)));
    // Installed clients, transport registration and live duty are distinct states.
    const beforeSetup=payload.length;
    codex.waiting=false;pair.shift={state:'none'};
    clientFlags.codex={registered:true,launch:'',detected:false,connected:false};
    await tick();await click('mirrorQuick');await seen('#panelBody','未找到 ChatGPT');
    assert.equal(await btn('开启双方值班','#panelBody').count(),0);
    clientFlags.codex={};clientFlags.workbuddy={paused:true,registered:false,connected:false};
    await tick();await seen('#panelBody','WorkBuddy 已暂停');
    assert.equal(await btn('开启双方值班','#panelBody').count(),0);
    assert.deepEqual(syncOps,[]);assert.deepEqual(starts(),[start,start]);
    assert.equal(payload.length,beforeSetup);
    await click('panelClose');
    clientFlags.workbuddy={registered:false,connected:false};
    await tick();
    const retained='请为周五下午的读书会写一条通知。';
    await page.fill('#composerInput',retained);await page.press('#composerInput','Enter');
    await btn('配置并开启值班','#panelBody').click();
    await seen('#panelBody .duty-state','WorkBuddy · 等待接单');
    assert.deepEqual(syncOps,[{client:'workbuddy',action:'auto'}]);
    assert.deepEqual(starts(),[start,start,start]);
    codex.waiting=true;pair.codex_pending=false;await tick();
    await seen('#panelBody .duty-state','ChatGPT · 正在值班');await seen('#panelBody','等待 WorkBuddy');
    assert.doesNotMatch(await panel.innerText(),/在 ChatGPT[^。\n]*点(?:击)?[「“]?发送/);
    const refresh=btn('等待接单 · 刷新','#panelBody');
    await refresh.focus();
    clientFlags.codex.last_seen=12345;await tick();
    assert(await refresh.evaluate(n=>document.activeElement===n),'Heartbeat must not reset keyboard focus');
    clientFlags.workbuddy.connected=true;pair.shift.state='ready';await tick();
    const sendDraft=btn('发送已保留的问题','#panelBody');
    await sendDraft.waitFor();assert.equal(payload.length,beforeSetup);
    assert.equal(await page.inputValue('#composerInput'),retained);
    await shot('draft-ready');await sendDraft.click();await seen('.msg-text',retained);
    await page.locator('.bc-job').last().getByText('已完成',{exact:false}).waitFor();
    assert.equal(payload.length,beforeSetup+1);assert.equal(payload.at(-1).text,retained);
    assert.equal(payload.at(-1).mode,'discuss');assert.deepEqual(starts(),[start,start,start]);
    // Reuse the latest fixture job without retrying or changing the server-side record.
    recovery={status:'failed',resume:'legacy',detail:'旧版讨论的接单方式已变更',completed:0,needed:[]};
    await tick();await seen('.bc-job.failed','旧版讨论');
    const failedRow=page.locator('.msg-row').filter({has:page.locator('.bc-job.failed')}).last();
    assert.equal(await failedRow.getByRole('button',{name:/重试|从第.*步继续/}).count(),0);
    recovery={status:'failed',resume:'desktop',detail:'汇总中断',completed:2,needed:['codex'],actor:'codex',step:3};
    pair.shift={state:'none'};await tick();
    const resume=failedRow.getByRole('button',{name:'从第 3 步继续',exact:true});
    await resume.waitFor();assert(await resume.isEnabled());
    assert.equal(payload.length,beforeSetup+1);
    // Only the lead owes the final reply. An absent reviewer must not block or restart.
    codex.waiting=false;clientFlags.workbuddy={paused:true,launch:''};await tick();
    await failedRow.getByRole('button',{name:'恢复值班并继续',exact:true}).click();
    await seen('#panelBody','只剩定稿');
    assert.equal(await panel.locator('.duty-state').count(),1);
    await btn('开启 ChatGPT 值班','#panelBody').click();await seen('#panelBody','等待接单');
    assert.deepEqual(pairOps.at(-1),{action:'chat',room_id:'local'});
    codex.waiting=true;pair.codex_pending=false;await tick();
    await btn('从第 3 步继续','#panelBody').waitFor();
    await layout();await shot('resume-final');await click('panelClose');
    assert.equal(payload.length,beforeSetup+1);
    clientFlags.workbuddy={};recovery=null;pair.shift={state:'ready'};
    preview=true;await tick();
  }
  await page.fill('#composerInput','');await rounds.selectOption('1');
  await click('mirrorQuick');await page.locator('.pair-extra summary').click();await btn('双端留全文 · 本地助理','#panelBody').click();await seen('#panelBody','40,000');await seen('#panelBody','额外调用 1 次');
 await btn('取消','#panelBody').click();await checkSwitch('双端留全文',false);
 assert(!operations.some(o=>o.field==='mirror'));
 await control('双端留全文').click();await shot('confirm');await btn('确认启用','#panelBody').click();await checkSwitch('双端留全文',true);
 assert.deepEqual(operations.at(-1),{op:'set',room_id:'local',field:'mirror',value:true});
 await checkSwitch('自动打开 Codex',false);await checkSwitch('保留客户端会话',true);
 await click('panelClose');
 await click('targetDiscuss');await seen('#agentExecControls','3 次');
 assert(!(await page.locator('#agentExecControls').innerText()).includes('3 + 1'));
 if(!live){
   // An old room with mirroring enabled must still use both desktop agents for discussion.
   preview=false;codex.waiting=false;codex.configured=true;await tick();
   await blocked('原频道里的讨论草稿');
   preview=true;await tick();
 }
 await click('targetRelay');await seen('#agentExecControls','2 + 1');
 await send('请接力写一则周三活动预告。');
 await page.locator('.bc-job').last().getByText('已完成',{exact:false}).waitFor();
 await page.locator('.transcript-link').last().waitFor();
 assert.equal(payload.at(-1).mode,'relay');
 await click('nativeThreads');await checkSwitch('双端留全文',true);
 await seen('#recentTranscripts','查看全文');await layout();await shot('native');
 await btn('查看全文','#recentTranscripts').first().click();await page.locator('#transcriptText').waitFor();
 const full=await page.inputValue('#transcriptText');
 for(const s of ['Codex','WorkBuddy','周三活动预告'])assert(full.includes(s),s);
 assert(await page.locator('#transcriptText').evaluate(n=>n.readOnly));
 assert.equal(operations.at(-1).op,'transcript');assert.equal(operations.at(-1).room_id,'local');
 await layout();await shot('transcript');
 await btn('复制全文','#panelBody').click();await seen('#panelToast','已复制');
 assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),full);
 await btn('返回','#panelBody').click();await checkSwitch('双端留全文',true);
 if(!live){
   await btn('查看全文','#recentTranscripts').last().click();await seen('#panelBody','超过 40,000 字');
   assert.equal((await page.inputValue('#transcriptText')).length,40001);
   await btn('返回','#panelBody').click();
   preview=false;
   for(const [state,word] of Object.entries({unconfigured:'未授权',inactive:'未启用',checking:'自检中',online:'在线',offline:'离线',error:'检查失败'})){
     assistant.state=state;await tick();await seen('#assistantAccess .assistant-badge',word);
     if(state==='checking')assert(await btn('检查中…','#assistantAccess').isDisabled());
   }
   preview=true;assistant.state='inactive';await tick();
 }
 await click('panelClose');await page.reload();await seen('#connLabel','模拟预览');
 await click('targetRelay');await seen('#mirrorQuick','已开启');
 await size(1040,710);await layout();await click('nativeThreads');await checkSwitch('双端留全文',true);await layout();
 await size(430,780);await layout();await shot('native-narrow');
 await btn('查看全文','#recentTranscripts').first().click();await page.locator('#transcriptText').waitFor();
 await layout();await shot('transcript-narrow');await click('panelClose');await layout();
 await click('nativeThreads');await control('双端留全文').click();await checkSwitch('双端留全文',false);
 await click('panelClose');await seen('#mirrorQuick','双人设置');
 assert(!operations.some(a=>a.op==='allow'||a.field==='duplex'));
 const authCount=()=>operations.filter(o=>o.op==='authorize').length;
 assert.equal(authCount(),0);assert(!operations.some(o=>o.op==='cancel_login'));
 if(!live){
   Object.assign(login_service,{issuer,status:'ready',detail:'请核对管理员域名。'});
    await click('mirrorQuick');await layout();await page.locator('.pair-extra summary').click();await btn('双端留全文 · 本地助理','#panelBody').click();await tick();await seen('#mirrorLogin','模拟预览已禁用真实授权');
   assert.equal(await btn('授权本地助理').count(),0);
   preview=false;assistant.state='unconfigured';await tick();
   const auth=btn('授权本地助理','#panelBody'),go=btn('继续授权','#panelBody'),cancel=btn('取消授权流程','#panelBody');
   await seen('#mirrorLogin',issuer);await layout();await auth.click();
   for(const s of [issuer,'本人发起','核对码','系统浏览器','读取和发消息','续期','加密保存'])await seen('#panelBody',s);
   await btn('取消','#panelBody').click();await seen('#mirrorLogin',issuer);
   assert.equal(authCount(),0);
   await auth.click();login_service.issuer='https://changed.example.invalid';await tick();
   await go.click();await seen('#panelToast','已改变');assert.equal(authCount(),0);
   login_service.issuer=issuer;await tick();await auth.click();await go.click();
   await seen('#mirrorLogin','mock1234');assert.equal(authCount(),1);
   await layout();await cancel.click();await seen('#mirrorLogin','本次授权已取消');
   assert.deepEqual(operations.at(-1),{op:'cancel_login'});
   await btn('取消','#panelBody').click();await seen('#assistantAccess',issuer);await layout();
   await auth.click();await go.click();await seen('#assistantAccess','mock1234');
   await cancel.click();await seen('#assistantAccess','本次授权已取消');
   await btn('WorkBuddy 接单设置','#assistantAccess').click();await seen('#agentStatus',issuer);
   await size(1300,980);await layout();
   assert.equal(await page.inputValue('#workbuddyRoute'),'auto');assert(!await btn('清除授权').isVisible());
   await page.fill('#assistantToken','demo-only');await auth.click();await seen('#panelToast','保存或清空');
   assert.equal(await page.inputValue('#assistantToken'),'demo-only');assert.equal(authCount(),2);
   await page.fill('#assistantToken','');await auth.click();await go.click();await seen('#agentStatus','mock1234');await shot('oauth');
   Object.assign(login_service,{status:'success',detail:'本地助理已授权。'});await tick();
   await seen('#agentStatus','本地助理已授权');assert.equal(authCount(),3);
   assert.equal(await page.inputValue('#workbuddyRoute'),'openapi');assert(await btn('清除授权').isVisible());
   Object.assign(login_service,{status:'error',detail:'授权已失效。'});await tick();await seen('#agentStatus','授权已失效');
   login_service.issuer='https://auth.example.invalid@other.example.invalid';await tick();
   assert.equal(await auth.count(),0);await click('panelClose');
 }
 await click('btnQuit');await btn('退出工作台','#panelBody').click();await seen('#ended','已退出');
 assert.equal(await done,0);assert.deepEqual(errors,[]);
 console.log('PASS dual desktop '+(live?'real loopback API':'offline transport mock')+' with simulated providers, mirror confirmation, separate intent permission, assistant probe, call count, read-only transcript/copy, persistence and responsive checks');
} catch(e) {
 if(page)await shot('error');console.error(errors);throw e;
} finally {
  if(ctx)await ctx.close();
  if(svc?.pid&&svc.exitCode===null&&svc.signalCode===null){
    // On Windows the preview process locks its working directory until exit.
    const closed=new Promise(resolve=>svc.once('close',resolve));
    if(svc.kill())await closed;
  }
  await fs.rm(folder,{recursive:true,force:true,maxRetries:5,retryDelay:100});
}
